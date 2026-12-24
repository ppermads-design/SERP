"""Базовые типы источников выдачи."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SerpItem:
    query: str
    region: str          # id региона, напр. "moscow"
    position: int
    url: str
    title: str = ""
    domain: str = ""
    engine: str = ""     # откуда пришёл результат: yandex | google | demo

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "region": self.region,
            "position": self.position,
            "url": self.url,
            "title": self.title,
            "domain": self.domain,
            "engine": self.engine,
        }


@dataclass
class SourceReport:
    """Отчёт о сборе: что удалось и что нет — честно, без тихих подстановок."""
    source: str
    ok: bool = True
    fetch_failed: list[dict] = field(default_factory=list)   # {query, region, reason}
    fetched: int = 0
    notes: list[str] = field(default_factory=list)
    budget_used: int = 0          # обращений к платному источнику (XMLRiver)
    budget_limit: int = 0         # потолок обращений на прогон (0 = без лимита)


def norm_domain(url: str) -> str:
    from urllib.parse import urlparse
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def normalize_items(items: list[SerpItem]) -> list[SerpItem]:
    for it in items:
        if not it.domain:
            it.domain = norm_domain(it.url)
    return items
