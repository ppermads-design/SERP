"""Выбор источника выдачи по флагу --source."""
from __future__ import annotations

from ..config import PipelineConfig
from .base import SourceReport, SerpItem

SOURCES = ("demo", "direct", "xmlriver", "yandex_cloud")


def fetch(source: str, cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    if source == "demo":
        from . import demo
        return demo.fetch(cfg)
    if source == "direct":
        from . import direct
        return direct.fetch(cfg)
    if source == "xmlriver":
        from . import xmlriver
        return xmlriver.fetch(cfg)
    if source == "yandex_cloud":
        from . import yandex_cloud
        return yandex_cloud.fetch(cfg)
    raise ValueError(f"Неизвестный источник: {source}. Доступны: {', '.join(SOURCES)}")
