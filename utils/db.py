"""Supabase products table helper.

Supported environment variables:
  SUPABASE_URL
  SUPABASE_KEY
  SUPABASE_DB_KEY
  SUPABASE_SECRET_KEY
  SUPABASE_SERVICE_ROLE_KEY
  SUPABASE_SERVICE_KEY
  SUPABASE_ANON_KEY
  SUPABASE_PUBLISHABLE_KEY
  SUPABASE_MANAGEMENT_TOKEN
  SUPABASE_ACCESS_TOKEN

SUPABASE_KEY is kept for compatibility. If it contains an sbp_ management
token, this module resolves the matching database API key from Supabase's
Management API and uses that for PostgREST queries.
"""

from __future__ import annotations

import json
import os
from base64 import urlsafe_b64decode
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

_DEFAULT_URL = "https://oynefikqoibwtfpjlizv.supabase.co"
_DEFAULT_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im95bmVmaWtxb2lid3RmcGpsaXp2Iiwicm9sZSI6"
    "InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc3NjA1NzgwMywiZXhwIjoyMDkxNjMzODAzfQ"
    ".eCFcjx7gOhiv7mCyR2RiadndE9d6e6kVOWysHrarZTM"
)

_client_cache: Any = None
_resolved_key_cache: dict[str, tuple[str, str]] = {}


def _clean(value: str | None) -> str:
    return (value or "").strip().strip('"').strip("'")


def _project_ref_from_url(url: str) -> str:
    host = urlparse(url).netloc
    if not host:
        return ""
    return host.split(".", 1)[0]


def _jwt_payload(token: str) -> dict[str, Any]:
    if token.count(".") != 2:
        return {}
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(urlsafe_b64decode(payload.encode("utf-8")))
    except Exception:
        return {}


def _key_kind(key: str) -> str:
    if not key:
        return "missing"
    if key.startswith("sbp_"):
        return "management"
    if key.startswith("sb_secret_"):
        return "secret"
    if key.startswith("sb_publishable_"):
        return "publishable"
    payload = _jwt_payload(key)
    role = str(payload.get("role", ""))
    if role == "service_role":
        return "service_role"
    if role == "anon":
        return "anon"
    if key.startswith("eyJ"):
        return "jwt"
    return "unknown"


def _value_from_api_key_entry(entry: dict[str, Any]) -> str:
    for field in ("api_key", "secret", "key"):
        value = _clean(str(entry.get(field) or ""))
        if value:
            return value
    return ""


def _iter_api_key_entries(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if not isinstance(raw, dict):
        return []

    entries: list[dict[str, Any]] = []
    for value in raw.values():
        if isinstance(value, list):
            entries.extend(x for x in value if isinstance(x, dict))
    if not entries and any(k in raw for k in ("api_key", "secret", "key", "name", "type")):
        entries.append(raw)
    return entries


def _resolve_from_management_api(url: str, token: str) -> tuple[str, str]:
    ref = _project_ref_from_url(url)
    if not ref:
        raise RuntimeError("SUPABASE_URL does not contain a project ref")

    import httpx

    endpoint = f"https://api.supabase.com/v1/projects/{ref}/api-keys?reveal=true"
    response = httpx.get(
        endpoint,
        headers={"Authorization": f"Bearer {token}"},
        timeout=20.0,
    )
    response.raise_for_status()
    entries = _iter_api_key_entries(response.json())

    preferred: tuple[tuple[str, str], ...] = (
        ("default", "secret"),
        ("service_role", "legacy"),
        ("secret", "secret"),
        ("anon", "legacy"),
        ("default", "publishable"),
    )
    for name, typ in preferred:
        for entry in entries:
            if entry.get("name") == name and entry.get("type") == typ:
                value = _value_from_api_key_entry(entry)
                if value:
                    return value, f"{name}/{typ}"

    for entry in entries:
        value = _value_from_api_key_entry(entry)
        if value:
            return value, f"{entry.get('name', 'unknown')}/{entry.get('type', 'unknown')}"

    raise RuntimeError("Supabase Management API did not return a usable API key")


def resolve_supabase_key(url: str | None = None) -> tuple[str, str]:
    """Return the database API key and a non-secret description of its source."""
    resolved_url = _clean(url or os.environ.get("SUPABASE_URL")) or _DEFAULT_URL
    cache_seed = "|".join(
        _clean(os.environ.get(name))
        for name in (
            "SUPABASE_DB_KEY",
            "SUPABASE_SECRET_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "SUPABASE_SERVICE_KEY",
            "SUPABASE_ANON_KEY",
            "SUPABASE_PUBLISHABLE_KEY",
            "SUPABASE_KEY",
            "SUPABASE_MANAGEMENT_TOKEN",
            "SUPABASE_ACCESS_TOKEN",
        )
    )
    cache_key = f"{resolved_url}|{cache_seed}"
    if cache_key in _resolved_key_cache:
        return _resolved_key_cache[cache_key]

    for name in (
        "SUPABASE_DB_KEY",
        "SUPABASE_SECRET_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_SERVICE_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_PUBLISHABLE_KEY",
    ):
        key = _clean(os.environ.get(name))
        if key:
            result = (key, name)
            _resolved_key_cache[cache_key] = result
            return result

    key = _clean(os.environ.get("SUPABASE_KEY"))
    management_token = _clean(os.environ.get("SUPABASE_MANAGEMENT_TOKEN")) or _clean(
        os.environ.get("SUPABASE_ACCESS_TOKEN")
    )

    if key and _key_kind(key) != "management":
        result = (key, f"SUPABASE_KEY/{_key_kind(key)}")
        _resolved_key_cache[cache_key] = result
        return result

    token = management_token or key
    if token:
        resolved, source = _resolve_from_management_api(resolved_url, token)
        result = (resolved, f"management:{source}")
        _resolved_key_cache[cache_key] = result
        return result

    result = (_DEFAULT_KEY, "default/service_role")
    _resolved_key_cache[cache_key] = result
    return result


def get_client():
    """Return a cached Supabase client."""
    global _client_cache
    if _client_cache is None:
        from supabase import create_client

        url = _clean(os.environ.get("SUPABASE_URL")) or _DEFAULT_URL
        key, _source = resolve_supabase_key(url)
        _client_cache = create_client(url, key)
    return _client_cache


get_supabase_client = get_client


def fetch_all_products(country: str = "SG") -> list[dict[str, Any]]:
    """Fetch all non-deleted products for a country."""
    sb = get_client()
    r = (
        sb.table("products")
        .select("*")
        .eq("country", country)
        .is_("deleted_at", "null")
        .order("crawled_at", desc=True)
        .execute()
    )
    return r.data or []


def fetch_kup_products(country: str = "SG") -> list[dict[str, Any]]:
    """Fetch KUP pipeline products for a country."""
    sb = get_client()
    r = (
        sb.table("products")
        .select("*")
        .eq("country", country)
        .eq("source_name", f"{country}:kup_pipeline")
        .is_("deleted_at", "null")
        .execute()
    )
    return r.data or []


def upsert_product(row: dict[str, Any]) -> bool:
    """Upsert one product row into Supabase."""
    sb = get_client()
    now = datetime.now(timezone.utc).isoformat()
    row.setdefault("crawled_at", now)
    row.setdefault("confidence", 0.5)
    try:
        sb.table("products").upsert(
            row,
            on_conflict="country,source_name,source_url",
        ).execute()
        return True
    except Exception:
        return False
