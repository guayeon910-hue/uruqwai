"""Farmacia El Tunel crawler.

El Tunel search pages render product cards server-side and include a small JSON
payload per product with ``precioMonto``.  That makes it a good fallback source
for INNs that are absent from Farmacia Rex.
"""

from __future__ import annotations

import asyncio
import html
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup  # type: ignore[import]

from utils.uy_parser import ParsedDrug, apply_observed_price, apply_query_inn, parse_drug_text

BASE_URL = "https://eltunel.com.uy"
SEARCH_URL = BASE_URL + "/salud?q={term}"
RATE_LIMIT_DELAY = 0.4

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-UY,es;q=0.9",
}


@dataclass
class ElTunelRaw:
    product_name: str
    price_uyu: str
    url: str
    available: bool
    raw_text: str


def _abs_url(href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    return BASE_URL + href


def _price_from_card(card_html: str) -> str | None:
    decoded = html.unescape(card_html)
    m = re.search(r'"precioMonto"\s*:\s*([0-9]+(?:\.[0-9]+)?)', decoded)
    if m:
        return m.group(1)
    text = BeautifulSoup(card_html, "html.parser").get_text(" ", strip=True)
    m = re.search(r"\$\s*([\d.]+(?:,\d{1,2})?)", text)
    return m.group(1) if m else None


def _parse_listing(page_html: str) -> list[ElTunelRaw]:
    soup = BeautifulSoup(page_html, "html.parser")
    rows: list[ElTunelRaw] = []

    for card in soup.select(".it[data-codprod], .it[data-codProd]"):
        link = card.select_one("a[href]")
        if not link:
            continue
        href = str(link.get("href") or "")
        if "/catalogo/" not in href:
            continue
        name = str(link.get("title") or "").strip()
        if not name:
            img = card.select_one("img[alt]")
            name = str(img.get("alt") if img else "").strip()
        if not name:
            continue

        price = _price_from_card(str(card))
        if not price:
            continue

        available = str(card.get("data-disp") or "") != "0"
        url = _abs_url(href)
        raw_text = f"{name} $ {price}"
        rows.append(
            ElTunelRaw(
                product_name=name,
                price_uyu=price,
                url=url,
                available=available,
                raw_text=raw_text,
            )
        )
    return rows


async def crawl_eltunel(
    inn_name: str,
    max_items: int = 20,
) -> list[ParsedDrug | None]:
    url = SEARCH_URL.format(term=quote(inn_name, safe=""))
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        html_text = resp.text

    raw_items = _parse_listing(html_text)[:max_items]
    await asyncio.sleep(RATE_LIMIT_DELAY)

    parsed: list[ParsedDrug | None] = []
    for raw in raw_items:
        drug = await parse_drug_text(
            raw_text=raw.raw_text,
            source_site="eltunel",
            source_url=raw.url,
        )
        drug = apply_observed_price(drug, raw.price_uyu)
        drug = apply_query_inn(drug, inn_name)
        if drug:
            drug.extra["available"] = raw.available
        parsed.append(drug)
    return parsed
