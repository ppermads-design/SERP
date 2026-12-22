"""Демо-источник: фикстуры, полностью офлайн.

Используется для разработки, тестов и первого знакомства с интерфейсом,
когда ключей API нет. Данные синтетические — об этом честно сообщается
в интерфейсе (баннер «ДЕМО-ДАННЫЕ») и в экспортных файлах.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..config import PipelineConfig
from .base import SourceReport, SerpItem, normalize_items

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def fetch(cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    path = FIXTURES / "demo_serp.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = [
        SerpItem(
            query=r["query"],
            region=r["region"],
            position=int(r["position"]),
            url=r["url"],
            title=r.get("title", ""),
            domain=r.get("domain", ""),
        )
        for r in raw.get("results", [])
        if int(r["position"]) <= cfg.depth   # та же семантика глубины, что у живых источников
    ]
    report = SourceReport(source="demo", ok=True, fetched=len(items))
    report.notes.append(
        f"ДЕМО-ДАННЫЕ: синтетическая выдача ({len(items)} позиций), "
        "живые источники не обращались."
    )
    for it in items:
        it.engine = "demo"
    return normalize_items(items), report


def load_pages_fixture() -> dict:
    """fixture по структуре страниц: {domain: {...}} — для demo и как заглушка."""
    path = FIXTURES / "demo_pages.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
