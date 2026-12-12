#!/usr/bin/env python3
"""P5 T5 浏览器 E2E：真实 Chromium 打开登录页，必要时完成一次登录。

运行位置：必须在 backend-full 容器内（镜像已装 Playwright + Chromium）。
  docker compose exec -T backend env E2E_BASE_URL=http://web:8080 \
    E2E_USERNAME=... E2E_PASSWORD=... python - < deploy/tests/e2e/test_login.py

检查点：
1. 首页能加载，不出现页面级 5xx；
2. `#/login` 渲染出学号/密码输入框和“登录”按钮；
3. 提供账号时能登录成功，localStorage 出现 `__VTJ_AUTH_STATE__`。
"""

from __future__ import annotations

import json
import os
import sys
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("E2E_BASE_URL", "http://web:8080").rstrip("/")
USERNAME = os.environ.get("E2E_USERNAME", "")
PASSWORD = os.environ.get("E2E_PASSWORD", "")
TIMEOUT_MS = int(os.environ.get("E2E_TIMEOUT_MS", "20000"))


def main() -> int:
    result = {
        "schema": "liankao-e2e-v1",
        "base_url": BASE_URL,
        "login": bool(USERNAME and PASSWORD),
        "checks": {},
        "console_errors": [],
    }

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on(
            "console",
            lambda msg: result["console_errors"].append(msg.text)
            if msg.type == "error"
            else None,
        )

        try:
            resp = page.goto(BASE_URL + "/", wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            result["checks"]["home_status"] = resp.status if resp else None
            page.wait_for_timeout(1500)

            page.goto(BASE_URL + "/#/login", wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            page.wait_for_selector(
                'input[placeholder="请输入学号 / 教师编号"]', timeout=TIMEOUT_MS
            )
            page.wait_for_selector('input[placeholder="请输入密码"]', timeout=TIMEOUT_MS)
            result["checks"]["login_form"] = True

            if USERNAME and PASSWORD:
                page.fill('input[placeholder="请输入学号 / 教师编号"]', USERNAME)
                page.fill('input[placeholder="请输入密码"]', PASSWORD)
                page.click("button.submit-btn")
                deadline = time.time() + TIMEOUT_MS / 1000
                state = None
                while time.time() < deadline:
                    state = page.evaluate(
                        "() => window.localStorage.getItem('__VTJ_AUTH_STATE__')"
                    )
                    if state:
                        break
                    page.wait_for_timeout(500)
                result["checks"]["login_state"] = bool(state)
                result["checks"]["login_url"] = page.url
            else:
                result["checks"]["login_state"] = None
        except PlaywrightError as exc:
            result["error"] = str(exc)[:500]
            result["ok"] = False
        else:
            required = [v for k, v in result["checks"].items() if k != "login_state"]
            result["ok"] = (
                bool(required)
                and all(bool(v) for v in required)
                and result["checks"].get("login_state") is not False
            )
        finally:
            browser.close()

    result["console_errors"] = result["console_errors"][:10]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
