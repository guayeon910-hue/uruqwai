"""Farmacia Rex (farmaciarex.uy) 경량 소매 크롤러.

수집 전략:
  정적 HTML 구조 → httpx + BeautifulSoup (Playwright 불필요)
  제품 상세 페이지: 가격·성분·재고량·할인율(Estás Ahorrando %) 파싱
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from urllib.parse import quote
import os

from bs4 import BeautifulSoup  # type: ignore[import]

from utils.uy_parser import ParsedDrug, apply_observed_price, apply_query_inn, parse_drug_text

BASE_URL = "https://farmaciarex.uy"
SEARCH_PATH = "/search"
RATE_LIMIT_DELAY = 1.0

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-UY,es;q=0.9",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
}


@dataclass
class RexRaw:
    product_name: str
    price_uyu: str
    savings_pct: float | None
    url: str
    raw_text: str


def _parse_rex_listing(html: str) -> list[RexRaw]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[RexRaw] = []

    for card in soup.select(
        ".product-item, .product-card, .item, article[class*='product']"
    ):
        name_el = card.select_one("h2, h3, .product-name, .name, [class*='title']")
        if not name_el:
            continue
        name = name_el.get_text(strip=True)
        if not name:
            continue

        price_el = card.select_one(
            ".price:not(.price-old), .product-price, [class*='price-current']"
        )
        if not price_el:
            continue
        price_raw = price_el.get_text(strip=True)
        price_clean = re.sub(r"[^\d.,]", "", price_raw).replace(",", ".")
        if not price_clean:
            continue

        savings_el = card.select_one("[class*='saving'], [class*='ahorrando'], .discount-pct")
        savings_pct: float | None = None
        if savings_el:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%", savings_el.get_text())
            if m:
                savings_pct = float(m.group(1))

        link_el = card.select_one("a[href]")
        product_url = (
            f"{BASE_URL}{link_el['href']}"
            if link_el and str(link_el["href"]).startswith("/")
            else (str(link_el["href"]) if link_el else "")
        )

        raw_text = f"{name} {price_raw}"
        items.append(
            RexRaw(
                product_name=name,
                price_uyu=price_clean,
                savings_pct=savings_pct,
                url=product_url,
                raw_text=raw_text,
            )
        )
    return items


LIVE = os.environ.get("PLAYWRIGHT_LIVE", "0") == "1"

async def crawl_rex(
    inn_name: str,
    max_pages: int = 3,
) -> list[ParsedDrug | None]:
    from playwright.async_api import async_playwright
    
    raw_items: list[RexRaw] = []
    
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=not LIVE)
        context = await browser.new_context(extra_http_headers=_HEADERS)
        page = await context.new_page()
        
        for page_num in range(1, max_pages + 1):
            url = f"{BASE_URL}{SEARCH_PATH}?q={quote(inn_name)}&page={page_num}"
            
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                await page.wait_for_timeout(2000)
                html = await page.content()
            except Exception as e:
                break
                
            page_items = _parse_rex_listing(html)
            if not page_items:
                break
            raw_items.extend(page_items)
            await asyncio.sleep(RATE_LIMIT_DELAY)
            
        await browser.close()

    parsed: list[ParsedDrug | None] = []
    for raw in raw_items:
        drug = await parse_drug_text(
            raw_text=raw.raw_text,
            source_site="rex",
            source_url=raw.url,
        )
        drug = apply_observed_price(drug, raw.price_uyu)
        drug = apply_query_inn(drug, inn_name)
        if drug and raw.savings_pct is not None:
            drug.extra["savings_pct"] = raw.savings_pct
        parsed.append(drug)
    return parsed
