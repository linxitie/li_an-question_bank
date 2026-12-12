# -*- coding: utf-8 -*-
"""Vault 同步器：fetch → 校验 → 暂存 → 原子发布 → 审计 → 回滚。

为什么坚持 releases/<sha> + current 符号链接：
    发布失败时只要不切链接，上一版就还在；回滚也只是切链接，
    不需要把几千个文件再拷一遍，更不会出现“删到一半”的空窗。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from .manifest import build_manifest, load_sources, manifest_json
from .registry import Registry, load_registry
from .validate import deletion_needs_approval, tree_sha256, validate_repo


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_git(args: list[str], *, env: dict | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if proc.returncode != 0:
        # 只回显 git 的 stderr；不要把带 token 的环境变量或 URL 打出来。
        raise RuntimeError(proc.stderr.strip() or f"git 退出码 {proc.returncode}")
    return proc.stdout.strip()


def _auth_env(source: dict) -> dict:
    env = os.environ.copy()
    if source.get("auth") != "token_file":
        return env
    token = Path(str(source["token_file"])).read_text(encoding="utf-8").strip()
    raw = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env.update(
        {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {raw}",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return env


def _mirror(vault_root: Path, module: str, source: dict) -> Path:
    cache = vault_root / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    mirror = cache / f"{module}.git"
    env = _auth_env(source)
    if not (mirror / "HEAD").exists():
        _run_git(["init", "--bare", str(mirror)], env=env)
        _run_git(["-C", str(mirror), "remote", "add", "origin", str(source["repo"])], env=env)
    else:
        _run_git(["-C", str(mirror), "remote", "set-url", "origin", str(source["repo"])], env=env)
    branch = str(source.get("branch") or "main")
    _run_git(["-C", str(mirror), "fetch", "--prune", "origin", f"+refs/heads/{branch}:refs/heads/{branch}"], env=env)
    return mirror


def _check_ancestor(mirror: Path, old: str, new: str) -> None:
    if not old or old == new:
        return
    proc = subprocess.run(
        ["git", "-C", str(mirror), "merge-base", "--is-ancestor", old, new],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"上游强推/历史改写：{old[:12]} 不是 {new[:12]} 的祖先，拒绝自动发布")


def _safe_extract(tar_path: Path, dest: Path) -> None:
    with tarfile.open(tar_path, "r:") as tar:
        for member in tar.getmembers():
            target = (dest / member.name).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise RuntimeError(f"tar 路径逃逸：{member.name}")
            if member.issym() or member.islnk():
                raise RuntimeError(f"tar 中禁止链接：{member.name}")
        tar.extractall(dest, filter="data")


def _extract_commit(mirror: Path, sha: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir(parents=True)
    tmp_tar = dest.parent / f".{dest.name}.tar"
    _run_git(["-C", str(mirror), "archive", "--format=tar", "--output", str(tmp_tar), sha])
    try:
        _safe_extract(tmp_tar, dest)
    finally:
        tmp_tar.unlink(missing_ok=True)


def _read_json(path: Path, default: dict) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _current_target(module_dir: Path) -> Path | None:
    current = module_dir / "current"
    if current.is_symlink():
        return current.resolve()
    if current.is_dir():
        return current
    return None


def _drop_dir_link(path: Path) -> None:
    """删 current：链接只删链接本身，目录副本才递归删。"""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_junction():
        path.rmdir()
    elif path.exists():
        shutil.rmtree(path)


def _switch_to(module_dir: Path, release: Path) -> None:
    """优先符号链接；Windows 无权限时退化为 junction，再退化为目录复制。"""
    current = module_dir / "current"
    tmp = module_dir / ".current.tmp"
    _drop_dir_link(tmp)
    try:
        os.symlink(os.path.join("releases", release.name), tmp, target_is_directory=True)
        try:
            os.replace(tmp, current)
        except OSError:
            _drop_dir_link(current)
            os.replace(tmp, current)
        return
    except OSError:
        _drop_dir_link(tmp)
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(tmp), str(release)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            _drop_dir_link(current)
            os.replace(tmp, current)
            return
    # 最后兜底：复制目录，保证功能可用（失去原子性，仅在无链接权限的开发机发生）。
    _drop_dir_link(tmp)
    shutil.copytree(release, tmp)
    _drop_dir_link(current)
    os.replace(tmp, current)


def _append_audit(module_dir: Path, entry: dict) -> None:
    audit = module_dir / "audit.jsonl"
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    try:
        with audit.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        raise RuntimeError(f"审计写入失败：{exc}") from exc


def _file_set(release: Path, content_root: str) -> set[str]:
    root = release / content_root
    return {
        f"{content_root}/{p.relative_to(root).as_posix()}"
        for p in root.rglob("*")
        if p.is_file() and not p.is_symlink()
    }


def publish_dir(
    *,
    module: str,
    repo_root: Path,
    vault_root: Path,
    registry: Registry,
    commit: str,
    repo: str = "",
    source: str = "git",
    manual: bool = False,
    operator: str = "vault-sync",
) -> dict:
    """校验并发布一个已展开的仓库快照。"""
    module_dir = vault_root / module
    for sub in ("releases", "staging"):
        (module_dir / sub).mkdir(parents=True, exist_ok=True)
    result = validate_repo(repo_root, module, registry)
    state = _read_json(module_dir / "state.json", {})
    if result.ok and state.get("commit") and commit and state["commit"] != commit:
        current = _current_target(module_dir)
        if current and current.is_dir():
            old_files = _file_set(current, registry.modules[module].content_root)
            new_files = set(result.files)
            need, removed, total = deletion_needs_approval(old_files, new_files)
            if need:
                result.add_error("vault", "deletion_approval", f"删除 {removed}/{total} 个文件，超过阈值，转人工审批")

    staging = module_dir / "staging" / commit
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(repo_root, staging)

    entry = {
        "ts": _now(),
        "module": module,
        "repo": repo,
        "sha": commit,
        "action": "publish",
        "result": "success",
        "file_count": len(result.files),
        "sha256": tree_sha256(staging) if result.ok else "",
        "operator": operator,
        "source": source,
        "error": "",
    }
    if not result.ok:
        entry.update(result="rejected", error="; ".join(f"{e.code}:{e.path}" for e in result.errors[:5]))
        _append_audit(module_dir, entry)
        return {"result": "rejected", "module": module, "commit": commit, "errors": [e.__dict__ for e in result.errors]}

    if manual:
        entry.update(result="pending_approval")
        _append_audit(module_dir, entry)
        return {"result": "pending_approval", "module": module, "commit": commit, "staging": str(staging)}

    release = module_dir / "releases" / commit
    if release.exists():
        shutil.rmtree(release)
    os.replace(staging, release)
    last_good = _current_target(module_dir)
    _switch_to(module_dir, release)

    new_state = {
        "module": module,
        "repo": repo,
        "branch": str(_read_json(module_dir / "state.json", {}).get("branch") or "main"),
        "commit": commit,
        "published_at": _now(),
        "file_count": len(result.files),
        "sha256": entry["sha256"],
        "result": "success",
        "source": source,
    }
    try:
        _append_audit(module_dir, entry)
        _write_json(module_dir / "state.json", new_state)
        _write_json(module_dir / "last-good.json", {"commit": commit, "published_at": _now()})
    except RuntimeError:
        if last_good:
            _switch_to(module_dir, last_good)
        raise
    return {"result": "success", "module": module, "commit": commit, "state": new_state}


def approve_staging(
    *,
    module: str,
    sha: str,
    vault_root: Path,
    registry: Registry,
    operator: str = "admin",
) -> dict:
    """把 manual_approve 暂存的版本正式发布（管理员审批入口）。"""
    module_dir = vault_root / module
    staging = module_dir / "staging" / sha
    if not staging.is_dir():
        raise RuntimeError(f"暂存版本不存在：{sha}")
    result = validate_repo(staging, module, registry)
    if not result.ok:
        raise RuntimeError("暂存版本校验未通过：" + "; ".join(f"{e.code}:{e.path}" for e in result.errors[:5]))

    state = _read_json(module_dir / "state.json", {})
    current = _current_target(module_dir)
    if current and current.is_dir():
        old_files = _file_set(current, registry.modules[module].content_root)
        need, removed, total = deletion_needs_approval(old_files, set(result.files))
        if need:
            raise RuntimeError(f"删除 {removed}/{total} 个文件，超过阈值，需人工二次确认")

    release = module_dir / "releases" / sha
    if release.exists():
        shutil.rmtree(release)
    os.replace(staging, release)
    last_good = current
    _switch_to(module_dir, release)

    entry = {
        "ts": _now(),
        "module": module,
        "repo": str(state.get("repo") or ""),
        "sha": sha,
        "action": "approve",
        "result": "success",
        "file_count": len(result.files),
        "sha256": tree_sha256(release),
        "operator": operator,
        "source": "manual",
        "error": "",
    }
    new_state = {
        "module": module,
        "repo": str(state.get("repo") or ""),
        "branch": str(state.get("branch") or "main"),
        "commit": sha,
        "published_at": _now(),
        "file_count": len(result.files),
        "sha256": entry["sha256"],
        "result": "success",
        "source": "manual",
    }
    try:
        _append_audit(module_dir, entry)
        _write_json(module_dir / "state.json", new_state)
        _write_json(module_dir / "last-good.json", {"commit": sha, "published_at": _now()})
    except RuntimeError:
        if last_good:
            _switch_to(module_dir, last_good)
        raise
    return {"result": "success", "module": module, "commit": sha, "state": new_state}


def sync_source(source: dict, *, vault_root: Path, registry: Registry) -> dict:
    module = str(source["module"])
    mirror = _mirror(vault_root, module, source)
    branch = str(source.get("branch") or "main")
    sha = _run_git(["-C", str(mirror), "rev-parse", f"refs/heads/{branch}"])
    module_dir = vault_root / module
    state = _read_json(module_dir / "state.json", {})
    _check_ancestor(mirror, str(state.get("commit") or ""), sha)

    with tempfile.TemporaryDirectory(prefix=f"vault-{module}-") as tmp:
        repo_root = Path(tmp) / "repo"
        _extract_commit(mirror, sha, repo_root)
        manual = source.get("mode") == "manual_approve"
        return publish_dir(
            module=module,
            repo_root=repo_root,
            vault_root=vault_root,
            registry=registry,
            commit=sha,
            repo=str(source.get("repo") or ""),
            source="git",
            manual=manual,
            operator=str(source.get("operator") or "vault-sync"),
        )


def sync_all(
    *,
    vault_root: Path,
    sources_file: Path,
    registry: Registry,
    host: str = "github.com",
    allowed_hosts: tuple[str, ...] | None = None,
) -> list[dict]:
    # host 保留给 CLI 的旧调用；server 侧传入完整的 VAULT_SYNC_ALLOWED_HOSTS。
    sources = load_sources(sources_file, registry, allowed_hosts=allowed_hosts or (host,))
    results = []
    for source in sources:
        try:
            results.append(sync_source(source, vault_root=vault_root, registry=registry))
        except Exception as exc:  # 单个源失败不能拖垮其他源
            module = str(source.get("module"))
            module_dir = vault_root / module
            module_dir.mkdir(parents=True, exist_ok=True)
            _append_audit(
                module_dir,
                {
                    "ts": _now(),
                    "module": module,
                    "repo": str(source.get("repo") or ""),
                    "sha": "",
                    "action": "publish",
                    "result": "failed",
                    "file_count": 0,
                    "sha256": "",
                    "operator": "vault-sync",
                    "error": str(exc)[:500],
                },
            )
            results.append({"result": "failed", "module": module, "error": str(exc)})
    return results


def status(module: str, vault_root: Path) -> dict:
    module_dir = vault_root / module
    state = _read_json(module_dir / "state.json", {})
    audit = []
    audit_path = module_dir / "audit.jsonl"
    if audit_path.is_file():
        lines = audit_path.read_text(encoding="utf-8").splitlines()[-20:]
        for line in lines:
            try:
                audit.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    current = _current_target(module_dir)
    return {
        "module": module,
        "state": state,
        "current": (current.name if current and current.name != "current" else state.get("commit")),
        "audit": audit,
    }


def rollback(module: str, vault_root: Path, sha: str = "", operator: str = "ops") -> dict:
    module_dir = vault_root / module
    if sha:
        release = module_dir / "releases" / sha
    else:
        last = _read_json(module_dir / "last-good.json", {})
        release = module_dir / "releases" / str(last.get("commit") or "")
    if not release.is_dir():
        raise RuntimeError(f"找不到可回滚的版本：{release}")
    _switch_to(module_dir, release)
    state = _read_json(module_dir / "state.json", {})
    state.update({"commit": release.name, "published_at": _now(), "result": "rollback"})
    _write_json(module_dir / "state.json", state)
    _append_audit(
        module_dir,
        {
            "ts": _now(),
            "module": module,
            "repo": state.get("repo", ""),
            "sha": release.name,
            "action": "rollback",
            "result": "success",
            "file_count": state.get("file_count", 0),
            "sha256": state.get("sha256", ""),
            "operator": operator,
            "error": "",
        },
    )
    return {"result": "success", "module": module, "commit": release.name}


def export_bundle(module: str, vault_root: Path, output: Path | None = None) -> Path:
    module_dir = vault_root / module
    current = _current_target(module_dir)
    if not current or not current.is_dir():
        raise RuntimeError(f"{module} 没有可导出的 current")
    state = _read_json(module_dir / "state.json", {})
    files = {
        p.relative_to(current).as_posix(): _sha256_file(p)
        for p in current.rglob("*")
        if p.is_file() and not p.is_symlink()
    }
    manifest = build_manifest(
        module,
        repo=str(state.get("repo") or ""),
        commit=str(state.get("commit") or current.name),
        file_count=len(files),
        sha256=tree_sha256(current),
        source="offline",
        exported_at=_now(),
        files=files,
    )
    output = output or (module_dir / "exports" / f"{module}-bundle.tar.gz")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"bundle-{module}-") as tmp:
        root = Path(tmp)
        (root / "manifest.json").write_text(manifest_json(manifest), encoding="utf-8")
        spec = load_registry().modules[module]
        (root / "vault.source.yaml").write_text(
            "schema_version: 1\n"
            "connector: liankao-vault\n"
            f"module: {module}\n"
            f"owner: {state.get('owner') or 'offline'}\n"
            f"branch: {state.get('branch') or 'main'}\n"
            f"content_root: {spec.content_root}\n"
            "publish_mode: auto\n",
            encoding="utf-8",
        )
        with tarfile.open(output, "w:gz") as tar:
            tar.add(root / "manifest.json", arcname="manifest.json")
            tar.add(root / "vault.source.yaml", arcname="vault.source.yaml")
            for child in current.iterdir():
                tar.add(child, arcname=child.name)
    return output


def import_bundle(bundle: Path, vault_root: Path, registry: Registry, operator: str = "ops") -> dict:
    with tempfile.TemporaryDirectory(prefix="vault-import-") as tmp:
        root = Path(tmp)
        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                target = (root / member.name).resolve()
                if not str(target).startswith(str(root.resolve())):
                    raise RuntimeError(f"bundle 路径逃逸：{member.name}")
                if member.issym() or member.islnk():
                    raise RuntimeError(f"bundle 中禁止链接：{member.name}")
            tar.extractall(root, filter="data")
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        module = str(manifest.get("module") or "")
        if module not in registry.modules:
            raise RuntimeError(f"bundle 模块非法：{module}")
        commit = str(manifest.get("commit") or f"offline-{_sha256_file(bundle)[:12]}")
        repo_root = root
        return publish_dir(
            module=module,
            repo_root=repo_root,
            vault_root=vault_root,
            registry=registry,
            commit=commit,
            repo=str(manifest.get("repo") or ""),
            source="offline",
            operator=operator,
            manual=False,
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="联邦 Vault 同步器")
    parser.add_argument("--vault-root", default=os.environ.get("VAULT_ROOT", "/srv/liankao/vaults"))
    parser.add_argument("--sources", default=os.environ.get("VAULT_SOURCES", "deploy/vault-sources.yaml"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sync = sub.add_parser("sync")
    sync.add_argument("module", nargs="?")
    status_parser = sub.add_parser("status")
    status_parser.add_argument("module", nargs="?")
    rb = sub.add_parser("rollback")
    rb.add_argument("module")
    rb.add_argument("sha", nargs="?", default="")
    ex = sub.add_parser("export")
    ex.add_argument("module")
    im = sub.add_parser("import")
    im.add_argument("bundle", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    registry = load_registry()
    vault_root = Path(args.vault_root)
    if args.cmd == "sync":
        if args.module:
            sources = load_sources(Path(args.sources), registry)
            source = next((s for s in sources if s["module"] == args.module), None)
            if source is None:
                raise SystemExit(f"未配置模块：{args.module}")
            out = [sync_source(source, vault_root=vault_root, registry=registry)]
        else:
            out = sync_all(vault_root=vault_root, sources_file=Path(args.sources), registry=registry)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if all(r.get("result") in {"success", "pending_approval"} for r in out) else 1
    if args.cmd == "status":
        modules = [args.module] if args.module else list(registry.module_ids)
        print(json.dumps({m: status(m, vault_root) for m in modules}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "rollback":
        print(json.dumps(rollback(args.module, vault_root, args.sha), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "export":
        print(export_bundle(args.module, vault_root))
        return 0
    if args.cmd == "import":
        print(json.dumps(import_bundle(args.bundle, vault_root, registry), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
