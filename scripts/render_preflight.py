#!/usr/bin/env python3
"""Render 배포 전 필수 점검 스크립트."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=False)
except Exception:
    pass


def _ok(name: str, value: str) -> str:
    return f"[OK] {name}: {value}"


def _warn(name: str, value: str) -> str:
    return f"[WARN] {name}: {value}"


def _check_env(name: str, required: bool = True) -> str:
    raw = os.environ.get(name, "")
    if raw.strip():
        return _ok(name, "set")
    if required:
        return _warn(name, "missing (required)")
    return _warn(name, "missing (optional)")


def _check_import(module_name: str) -> str:
    try:
        importlib.import_module(module_name)
        return _ok(f"import {module_name}", "available")
    except Exception as exc:  # pragma: no cover
        return _warn(f"import {module_name}", str(exc))


def _check_supabase_access() -> list[str]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from utils.db import fetch_kup_products, resolve_supabase_key

        _key, source = resolve_supabase_key()
        sg_rows = fetch_kup_products("SG")
        return [
            _ok("supabase key source", source),
            _ok("supabase SG KUP products", str(len(sg_rows))),
        ]
    except Exception as exc:  # pragma: no cover
        return [_warn("supabase data access", str(exc)[:180])]


def _check_render_yaml() -> list[str]:
    render_yaml = ROOT / "render.yaml"
    if not render_yaml.is_file():
        return [_warn("render.yaml", "not found")]

    try:
        import yaml  # type: ignore
    except Exception as exc:  # pragma: no cover
        return [_ok("render.yaml", "found"), _warn("render.yaml parse", str(exc))]

    try:
        data = yaml.safe_load(render_yaml.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # pragma: no cover
        return [_ok("render.yaml", "found"), _warn("render.yaml parse", str(exc))]

    services = data.get("services") or []
    if not services:
        return [_ok("render.yaml", "found"), _warn("render services", "empty")]

    service = services[0]
    auto_trigger = service.get("autoDeployTrigger")
    return [
        _ok("render.yaml", "found"),
        _ok("render region", "singapore")
        if service.get("region") == "singapore"
        else _warn("render region", f"expected singapore, got {service.get('region')!r}"),
        _ok("render healthCheckPath", "/api/health")
        if service.get("healthCheckPath") == "/api/health"
        else _warn("render healthCheckPath", f"expected /api/health, got {service.get('healthCheckPath')!r}"),
        _ok("render autoDeployTrigger", "commit")
        if auto_trigger == "commit"
        else _warn("render autoDeployTrigger", f"expected commit, got {auto_trigger!r}"),
    ]


def main() -> int:
    print("== Render Preflight ==")
    print(f"root: {ROOT}")
    print()

    checks = [
        _check_env("SUPABASE_URL"),
        _check_env("SUPABASE_KEY"),
        _check_env("ANTHROPIC_API_KEY", required=False),
        _check_env("CLAUDE_API_KEY", required=False),
        _check_env("PERPLEXITY_API_KEY", required=False),
        _check_env("PBS_FETCH", required=False),
        _check_import("fastapi"),
        _check_import("uvicorn"),
        _check_import("reportlab"),
    ]
    checks.extend(_check_render_yaml())
    checks.extend(_check_supabase_access())
    for line in checks:
        print(line)

    procfile = ROOT / "Procfile"
    if procfile.is_file():
        print(_ok("Procfile", "found"))
    else:
        print(_warn("Procfile", "not found"))

    print()
    print("Tip: Render health check path is /api/health")
    return 0


if __name__ == "__main__":
    sys.exit(main())
