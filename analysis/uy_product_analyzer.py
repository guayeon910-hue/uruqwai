"""Uruguay product-level export analysis.

This module keeps the Uruguay dashboard away from Singapore/PBS-specific
analysis paths. It builds the first-process result object expected by the
frontend from Uruguay product metadata and the live UY crawl result.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


SOURCE_URLS = {
    "rex": "https://farmaciarex.uy/",
    "farmashop": "https://tienda.farmashop.com.uy/",
    "farmauy": "https://farma.uy/",
    "sanroque": "https://sanroque.com.uy/",
    "sice": "https://www.comprasestatales.gub.uy/",
    "farmacity": "https://www.farmacity.com.uy/",
    "eltunel": "https://eltunel.com.uy/",
    "antartida": "https://www.farmaciaantartida.com.uy/",
}


SOURCE_NAMES = {
    "rex": "Farmacia Rex",
    "farmashop": "Farmashop",
    "farmauy": "Farma.uy",
    "sanroque": "San Roque",
    "sice": "SICE/ARCE",
    "farmacity": "Farmacity Uruguay",
    "eltunel": "Farmacia El Tunel",
    "antartida": "Farmacia Antartida",
}


def _first_fob_item(crawl_data: dict[str, Any] | None, keyword: str) -> dict[str, Any]:
    if not crawl_data:
        return {}
    fob_results = crawl_data.get("fob_results") or {}
    items = fob_results.get(keyword) or []
    if isinstance(items, list) and items and isinstance(items[0], dict):
        return items[0]
    return {}


def _source_price_uyu(source_price_usd: Any) -> float | None:
    try:
        usd = float(source_price_usd)
    except (TypeError, ValueError):
        return None
    if usd <= 0:
        return None
    try:
        from utils.uy_parser import _uyu_to_usd_rate

        rate = float(_uyu_to_usd_rate())
    except Exception:
        rate = 0.02481
    if rate <= 0:
        return None
    return round(usd / rate, 2)


def _source_names(source_sites: list[Any]) -> str:
    names = [
        SOURCE_NAMES.get(str(site), str(site))
        for site in source_sites
        if str(site).strip()
    ]
    return ", ".join(names) if names else "live Uruguay crawl sources"


def _source_records(source_sites: list[Any]) -> list[dict[str, str]]:
    records = [
        {
            "name": "MSP Uruguay - Ministerio de Salud Publica",
            "url": "https://www.gub.uy/ministerio-salud-publica/",
        },
        {
            "name": "SICE/ARCE Uruguay public procurement",
            "url": "https://www.comprasestatales.gub.uy/",
        },
    ]
    seen = set()
    for site in source_sites:
        key = str(site).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        records.append({
            "name": SOURCE_NAMES.get(key, key),
            "url": SOURCE_URLS.get(key, ""),
        })
    return records


async def analyze_uy_product(
    product_key: str,
    db_row: dict[str, Any] | None = None,
    crawl_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Uruguay-only first-process analysis result."""
    from reports.uy_report_content import get_product

    product = get_product(product_key)
    keyword = str(product.get("search_keyword") or product.get("inn") or product_key)
    total_collected = int((crawl_data or {}).get("total_collected", 0) or 0)
    summary = (crawl_data or {}).get("crawl_summary") or {}
    fob_item = _first_fob_item(crawl_data, keyword)
    source_sites = list(fob_item.get("source_sites") or [])
    source_count = int(fob_item.get("source_count") or total_collected or 0)
    source_label = str(fob_item.get("source_label") or "").strip()
    source_names = _source_names(source_sites)
    source_price_usd = fob_item.get("source_price_usd")
    source_price_uyu = _source_price_uyu(source_price_usd)
    base_fob = ((fob_item.get("base") or {}).get("fob_usd"))

    if total_collected:
        verdict = "조건부"
        rationale = (
            f"{product['trade_name']}은 우루과이 MSP 등록과 ASSE/SICE 조달 가능성을 전제로 "
            f"검토할 수 있습니다. 이번 실행에서 {keyword} 기준 우루과이 소매/조달 크롤링 "
            f"{total_collected}건을 확인했으며, 가격 전략은 현지 UYU 실거래가와 FOB 역산값을 "
            "함께 검증하는 조건부 진입이 적절합니다."
        )
        basis_trade = (
            f"가격 수집은 {source_names}에서 확인된 {source_count}건을 기준으로 했습니다. "
            f"평균 단위 소매가는 약 UYU {source_price_uyu:.2f} 수준입니다. "
            f"기준 FOB 역산값은 USD {float(base_fob):.4f} 수준으로 산출되었습니다."
            if source_price_uyu is not None and base_fob is not None
            else (
                f"가격 수집은 {source_names}에서 확인된 {source_count}건을 기준으로 했습니다. "
                "FOB 역산은 수집 가격과 UYU/USD 환율을 기준으로 보조 산정합니다."
            )
        )
        price_text = (
            f"우루과이 가격 포지셔닝은 {source_names}의 현지 UYU 소매가를 기준으로 "
            "경쟁 제품 대비 10~15% 할인 또는 동등 가격 전략을 우선 검토해야 합니다. "
            "공공 조달 진입 시에는 SICE 낙찰가와 ASSE 예산 기준을 별도로 대조해야 합니다."
        )
        confidence_note = (
            f"우루과이 전용 크롤링 결과 {total_collected}건을 반영했습니다. "
            "단, 일부 약국 사이트는 접근 제한 또는 선택자 변경으로 수집 범위가 제한될 수 있습니다."
        )
    else:
        verdict = "조건부"
        rationale = (
            f"{product['trade_name']}은 우루과이 MSP 등록 가능성은 검토할 수 있으나, "
            f"이번 실행에서 {keyword} 현지 가격 데이터가 수집되지 않아 가격 경쟁력 판단은 보류가 필요합니다. "
            "비우루과이 가격을 대체 기준으로 쓰지 않고, MSP/SICE/현지 약국가 확인 후 재평가해야 합니다."
        )
        basis_trade = (
            f"{keyword} 기준 live Uruguay crawl 결과는 0건입니다. "
            "현재 결과에는 비우루과이 가격을 대체 삽입하지 않았으며, SICE 공공조달과 MSP Vademecum, "
            "Farmashop/Farmacia Rex/San Roque의 수동 확인을 후속 조건으로 둡니다."
        )
        price_text = (
            "우루과이 가격 포지셔닝은 현지 UYU 가격 또는 SICE 낙찰가 확보 후 산정해야 합니다. "
            "데이터가 없는 경우 임의의 비우루과이 가격을 쓰지 않도록 차단했습니다."
        )
        confidence_note = (
            "우루과이 전용 분석 경로를 사용했지만 live crawl 수집 건수가 0건이므로 가격 판단 신뢰도는 제한적입니다."
        )

    basis_market = (
        f"우루과이는 남미 내 비교적 높은 1인당 GDP와 보편적 의료보장 체계를 가진 시장입니다. "
        f"{product.get('therapeutic', product.get('therapeutic_area', '해당 치료'))} 영역은 "
        "민간 약국 채널과 ASSE 공공 조달을 함께 검토해야 하며, "
        "현지 제조사와 수입 유통사의 가격 민감도가 높습니다."
    )
    basis_regulatory = (
        "우루과이 의약품 허가는 MSP가 관장하며, 공공 부문은 ASSE 및 ARCE/SICE 조달 절차와 연결됩니다. "
        "제품 등록, 라벨/스페인어 자료, GMP 문서, 동등성 또는 임상적 차별성 자료를 준비해야 합니다."
    )
    entry_pathway = (
        "MSP 제품 등록 사전 검토 -> 현지 파트너/수입자 지정 -> 민간 약국 가격 검증 -> "
        "ASSE/SICE 공공조달 참여 여부 판단"
    )
    risks = (
        "주요 리스크는 MSP 등록 자료 보완 요구, 현지 제네릭과의 가격 경쟁, 약국 사이트 접근 제한으로 인한 "
        "가격 표본 부족입니다. 진입 전 현지 파트너를 통해 MSP Vademecum 및 SICE 낙찰 이력을 교차 확인해야 합니다."
    )

    return {
        "product_id": product_key,
        "trade_name": product["trade_name"],
        "inn": product["inn"],
        "dosage_form": product.get("dosage", ""),
        "market_segment": "Uruguay prescription medicine",
        "product_type": product.get("category", product.get("type", "")),
        "hsa_reg": "Uruguay MSP registration target",
        "verdict": verdict,
        "verdict_en": "CONDITIONAL",
        "rationale": rationale,
        "basis_market_medical": basis_market,
        "basis_regulatory": basis_regulatory,
        "basis_trade": basis_trade,
        "key_factors": [
            "MSP registration readiness",
            "ASSE/SICE procurement fit",
            "Local UYU price competitiveness",
        ],
        "entry_pathway": entry_pathway,
        "price_positioning_pbs": price_text,
        "risks_conditions": risks,
        "section_source_map": {
            "제품 식별": "reports.uy_report_content + Supabase UY product rows",
            "가격/FOB": source_label or "Uruguay live crawl",
            "규제": "MSP/ASSE/ARCE/SICE Uruguay context",
        },
        "sources": _source_records(source_sites),
        "confidence_note": confidence_note,
        "analysis_model": "uy_static+crawl",
        "analysis_error": None,
        "claude_model_id": None,
        "claude_error_detail": None,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "price_uyu": source_price_uyu,
        "source_price_usd": source_price_usd,
        "base_fob_usd": base_fob,
        "uy_source_label": source_label,
        "uy_source_sites": source_sites,
        "uy_crawl_count": total_collected,
        "uy_crawl_summary": summary,
        "db_product_row_found": db_row is not None,
    }
