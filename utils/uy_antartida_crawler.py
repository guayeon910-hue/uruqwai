"""Farmacia Antartida crawler.

The site uses a Batitienda/Odoo-style HTML search.  The effective query
parameter is ``s`` rather than ``search``.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup  # type: ignore[import]

from utils.uy_parser import ParsedDrug, apply_observed_price, apply_query_inn, parse_drug_text

BASE_URL = "https://www.farmaciaantartida.com.uy"
SEARCH_URL = BASE_URL + "/shop?s={term}"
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
class AntartidaRaw:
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


def _amount_to_price(amount) -> str | None:
    if amount is None:
        return None
    sup = amount.select_one("sup")
    cents = ""
    if sup:
        cents = re.sub(r"\D", "", sup.get_text("", strip=True))
        sup.extract()
    whole_text = amount.get_text(" ", strip=True)
    whole_match = re.search(r"([\d.]+)", whole_text)
    if not whole_match:
        return None
    whole = whole_match.group(1)
    return f"{whole},{cents.zfill(2)}" if cents else whole


def _current_price(card) -> str | None:
    price_box = card.select_one(".price")
    if not price_box:
        return None
    amounts = price_box.select(".amount")
    if not amounts:
        return None
    return _amount_to_price(amounts[-1])


def _parse_listing(page_html: str) -> list[AntartidaRaw]:
    soup = BeautifulSoup(page_html, "html.parser")
    rows: list[AntartidaRaw] = []

    for card in soup.select(".product-list-item"):
        link = card.select_one('a[href*="/shop/product/"]')
        if not link:
            continue
        img = card.select_one("img[alt]")
        name = str((img.get("alt") if img else "") or "").strip()
        if not name:
            title = card.select_one(".kw-details-title, h3")
            name = title.get_text(" ", strip=True) if title else ""
        if not name:
            continue

        price = _current_price(card)
        if not price:
            continue

        href = str(link.get("href") or "")
        url = _abs_url(href)
        classes = " ".join(card.get("class") or [])
        available = "out_of_stock" not in classes and "sin_stock" not in classes
        raw_text = f"{name} $ {price}"
        rows.append(
            AntartidaRaw(
                product_name=name,
                price_uyu=price,
                url=url,
                available=available,
                raw_text=raw_text,
            )
        )
    return rows


async def crawl_antartida(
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
            source_site="antartida",
            source_url=raw.url,
        )
        drug = apply_observed_price(drug, raw.price_uyu)
        drug = apply_query_inn(drug, inn_name)
        if drug:
            drug.extra["available"] = raw.available
        parsed.append(drug)
    return parsed
