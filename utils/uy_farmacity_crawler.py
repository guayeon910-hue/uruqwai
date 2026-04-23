"""Farmacity Uruguay crawler.

Farmacity runs on VTEX and exposes the public catalog search endpoint.  This is
more reliable than scraping the rendered search page and gives us product name,
brand, URL, availability, and UYU offer price in one request.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from utils.uy_parser import ParsedDrug, apply_observed_price, apply_query_inn, parse_drug_text

BASE_URL = "https://www.farmacity.com.uy"
SEARCH_URL = BASE_URL + "/api/catalog_system/pub/products/search/{term}?_from=0&_to={to}"
RATE_LIMIT_DELAY = 0.4

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "es-UY,es;q=0.9",
}


@dataclass
class FarmacityRaw:
    product_name: str
    price_uyu: float
    list_price_uyu: float | None
    url: str
    brand: str
    available: bool
    raw_text: str


def _offer_from_product(product: dict[str, Any]) -> dict[str, Any]:
    items = product.get("items") or []
    if not items:
        return {}
    sellers = items[0].get("sellers") or []
    if not sellers:
        return {}
    return sellers[0].get("commertialOffer") or {}


def _parse_products(data: list[dict[str, Any]]) -> list[FarmacityRaw]:
    rows: list[FarmacityRaw] = []
    for product in data:
        offer = _offer_from_product(product)
        price = offer.get("Price")
        try:
            price_float = float(price)
        except (TypeError, ValueError):
            continue
        if price_float <= 0:
            continue

        list_price = offer.get("ListPrice")
        try:
            list_price_float = float(list_price) if list_price is not None else None
        except (TypeError, ValueError):
            list_price_float = None

        name = str(product.get("productName") or "").strip()
        if not name:
            continue
        brand = str(product.get("brand") or "").strip()
        url = str(product.get("link") or "").strip()
        available = bool(offer.get("IsAvailable", True))
        raw_text = " ".join(
            part for part in [name, brand, f"$ {price_float:.2f}"] if part
        )
        rows.append(
            FarmacityRaw(
                product_name=name,
                price_uyu=price_float,
                list_price_uyu=list_price_float,
                url=url,
                brand=brand,
                available=available,
                raw_text=raw_text,
            )
        )
    return rows


async def crawl_farmacity(
    inn_name: str,
    max_items: int = 20,
) -> list[ParsedDrug | None]:
    term = quote(inn_name, safe="")
    url = SEARCH_URL.format(term=term, to=max(0, max_items - 1))
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()

    if not isinstance(data, list):
        return []

    raw_items = _parse_products(data[:max_items])
    await asyncio.sleep(RATE_LIMIT_DELAY)

    parsed: list[ParsedDrug | None] = []
    for raw in raw_items:
        drug = await parse_drug_text(
            raw_text=raw.raw_text,
            source_site="farmacity",
            source_url=raw.url,
        )
        drug = apply_observed_price(drug, raw.price_uyu)
        drug = apply_query_inn(drug, inn_name)
        if drug:
            drug.extra["brand"] = raw.brand
            drug.extra["available"] = raw.available
            if raw.list_price_uyu is not None:
                drug.extra["list_price_uyu"] = raw.list_price_uyu
        parsed.append(drug)
    return parsed
