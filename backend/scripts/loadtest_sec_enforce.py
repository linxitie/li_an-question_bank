# -*- coding: utf-8 -*-
"""P6 阻断能力负载/精确性验收（纯 stdlib，不引入新依赖）。

用法（先起一个隔离副本服务）：
    python scripts/loadtest_sec_enforce.py --base-url http://127.0.0.1:8195 \
        --blocked-ip 198.18.0.66 --mode limited

四组场景：
  A 登录闸门精确性：同一 (IP, 账号) 30 并发只放行 10 次，换 IP / 换账号不受影响；
  B 封禁精确性：被封 IP 403 SEC_BLOCKED，其他 IP 401，/health 始终 200；
  C 吞吐/延迟：固定请求量下的 p50/p95（用于 off vs limited 对比）；
  D 浸泡：混合请求 N 次，0 个 5xx、0 个误封/误限。
退出码：0 全通过，1 有失败项。
"""
import argparse
import json
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from urllib.parse import urlencode, urlsplit

LOGIN_PATH = "/api/auth/login"
QUESTIONS_PATH = "/api/questions?page=1&page_size=1"
AUTH_PROBE_PATH = "/api/v1/security/status"


def call(base, path, method="GET", form=None, headers=None, timeout=15):
    u = urlsplit(base)
    conn = HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    hdrs = dict(headers or {})
    body = None
    if form is not None:
        body = urlencode(form)
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    started = time.perf_counter()
    try:
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read(4000)
        return resp.status, data.decode("utf-8", "replace"), (time.perf_counter() - started) * 1000
    except Exception as exc:  # noqa: BLE001 - 网络失败也要计数
        return 0, repr(exc), (time.perf_counter() - started) * 1000
    finally:
        conn.close()


def pct(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def check(results, name, ok, detail):
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(detail))


def scenario_login(base, results, concurrency=30):
    ip = "198.18.%d.%d" % (random.randint(1, 250), random.randint(1, 250))
    user = "p6_probe_%d" % random.randint(100000, 999999)
    form = {"username": user, "password": "wrong-password-p6", "client_type": "web"}
    headers = {"X-Forwarded-For": ip}

    def one(_):
        return call(base, LOGIN_PATH, "POST", form, headers)[0]

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        codes = list(pool.map(one, range(concurrency)))
    allowed = sum(1 for c in codes if c == 401)
    limited = sum(1 for c in codes if c == 429)
    other = [c for c in codes if c not in (401, 429)]
    check(results, "A1 同 IP+账号 30 并发恰好放行 10 次",
          allowed == 10 and limited == 20 and not other,
          {"ip": ip, "user": user, "401": allowed, "429": limited, "other": other[:5]})

    st_other_ip = call(base, LOGIN_PATH, "POST", form, {"X-Forwarded-For": "203.0.113.231"})[0]
    check(results, "A2 换 IP 不受影响（仍 401）", st_other_ip == 401, {"status": st_other_ip})

    other_user = {"username": user + "_2", "password": "wrong-password-p6", "client_type": "web"}
    st_other_user = call(base, LOGIN_PATH, "POST", other_user, headers)[0]
    check(results, "A3 同 IP 换账号不受影响（仍 401）", st_other_user == 401, {"status": st_other_user})
    return ip, user


def scenario_block(base, blocked_ip, results):
    if not blocked_ip:
        check(results, "B 封禁精确性", False, "未提供 --blocked-ip")
        return
    st, body, _ = call(base, AUTH_PROBE_PATH, headers={"X-Forwarded-For": blocked_ip})
    check(results, "B1 被封 IP 得 403 SEC_BLOCKED", st == 403 and "SEC_BLOCKED" in body,
          {"status": st, "body": body[:160]})
    st2, _, _ = call(base, AUTH_PROBE_PATH, headers={"X-Forwarded-For": "203.0.113.232"})
    check(results, "B2 其他 IP 不被误封（401）", st2 == 401, {"status": st2})
    st3, _, _ = call(base, "/health", headers={"X-Forwarded-For": blocked_ip})
    check(results, "B3 被封 IP 仍可探活 /health 200", st3 == 200, {"status": st3})
    st4, _, _ = call(base, "/readyz", headers={"X-Forwarded-For": blocked_ip})
    check(results, "B4 /readyz 不被阻断", st4 in (200, 503), {"status": st4})
    # 伪造头不能栽赃：不带可信代理的直连由 TCP 对端决定，这里只验证“本服务认为
    # 对端是 127.0.0.1（可信）”时 XFF 才生效，且被封 IP 不能通过改头绕过自身封禁。
    st5, _, _ = call(base, AUTH_PROBE_PATH, headers={"X-Forwarded-For": "203.0.113.233, " + blocked_ip})
    check(results, "B5 右侧伪造受害者 IP 不改变真实来源判定", st5 == 403,
          {"status": st5, "note": "可信代理解析从右往左取首个不可信" if st5 == 403 else "unexpected"})


def scenario_throughput(base, results, total=800, concurrency=32):
    lat, codes = [], []

    def one(i):
        path = QUESTIONS_PATH if i % 2 == 0 else "/api/v1/security/status"
        st, _, ms = call(base, path, headers={"X-Forwarded-For": "198.18.99.99"})
        return st, ms

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for st, ms in pool.map(one, range(total)):
            codes.append(st)
            lat.append(ms)
    bad = [c for c in codes if c == 0 or c >= 500]
    check(results, "C1 吞吐压测无连接失败/5xx", not bad,
          {"total": total, "bad": len(bad), "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95),
           "mean_ms": round(statistics.mean(lat), 2)})
    return {"p50": pct(lat, 50), "p95": pct(lat, 95), "mean": round(statistics.mean(lat), 2)}


def scenario_soak(base, results, total=3000, concurrency=32):
    paths = ["/health", QUESTIONS_PATH, "/api/v1/security/status", "/api/v1/questions"]
    codes = {}
    blocked = 0

    def one(i):
        return call(base, paths[i % len(paths)],
                    headers={"X-Forwarded-For": "198.18.%d.%d" % (i % 200 + 1, i % 250 + 1)})

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for st, body, _ms in pool.map(one, range(total)):
            codes[st] = codes.get(st, 0) + 1
            if "SEC_BLOCKED" in body or "SEC_RATE_LIMITED" in body or "SEC_SESSION_REVOKED" in body:
                blocked += 1
    server_err = sum(v for k, v in codes.items() if k == 0 or k >= 500)
    check(results, "D1 3000 请求浸泡：0 个 5xx/连接失败", server_err == 0, {"status": codes})
    # 业务自身的 429（若存在）不算误封；只看安全执行器返回的三个 code。
    check(results, "D2 3000 请求浸泡：0 个由安全执行器造成的误封/误限", blocked == 0,
          {"security_denials": blocked, "status": codes})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8195")
    ap.add_argument("--mode", default="limited")
    ap.add_argument("--blocked-ip", default=None)
    ap.add_argument("--skip-login", action="store_true")
    ap.add_argument("--skip-block", action="store_true")
    ap.add_argument("--skip-soak", action="store_true")
    ap.add_argument("--total", type=int, default=3000)
    args = ap.parse_args()

    results = []
    print("== loadtest %s mode=%s ==" % (args.base_url, args.mode))
    if not args.skip_login:
        scenario_login(args.base_url, results)
    if not args.skip_block:
        scenario_block(args.base_url, args.blocked_ip, results)
    throughput = scenario_throughput(args.base_url, results)
    if not args.skip_soak:
        scenario_soak(args.base_url, results, total=args.total)

    failed = [r for r in results if not r["ok"]]
    summary = {"mode": args.mode, "base_url": args.base_url, "throughput": throughput,
               "failed": len(failed), "checks": results}
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())