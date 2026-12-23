"""Агрегация выдачи по доменам и скоринг кандидатов в конкуренты.

Из сырых позиций (запрос × регион × позиция) собирается одна карточка
на домен: где встречается, по скольким запросам, какие позиции, как
публикует страницы. Затем — сортировка по score.

Требование заказчика: не менее 25 кандидатов (min_competitors в конфиге).
Если после фильтрации получилось меньше — пайплайн честно об этом пишет
и предлагает: увеличить depth, добавить запросы или расширить регионы.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import PipelineConfig
from .sources.base import SerpItem

# Бонус структуры публикации (предпочитаются сайты с отдельными страницами
# под запросы — требование заказчика).
STRUCTURE_SCORE = {
    "separate": 6.0,   # отдельные страницы под запросы
    "hub": 3.0,        # хабовая структура (разделы/рубрики)
    "homepage": 0.0,   # всё на главной
    "unknown": 1.0,
}
STRUCTURE_LABEL = {
    "separate": "Отдельные страницы под запросы",
    "hub": "Хабовая структура (разделы)",
    "homepage": "Всё на главной",
    "unknown": "Не определено",
}


@dataclass
class Candidate:
    domain: str
    title: str = ""
    regions: dict = field(default_factory=dict)        # region_id -> [positions]
    region_queries: dict = field(default_factory=dict)  # region_id -> {query: {pos, url}}
    queries: dict = field(default_factory=dict)        # query -> best position
    query_urls: dict = field(default_factory=dict)     # query -> url лучшей позиции
    best_url: str = ""                                 # url с лучшей позицией (для проверки)
    sample_urls: list[str] = field(default_factory=list)
    structure: str = "unknown"
    structure_note: str = ""
    score: float = 0.0
    # производные
    regions_count: int = 0
    queries_count: int = 0
    best_pos: int = 999
    avg_pos: float = 0.0
    top3_count: int = 0

    def finalize(self, depth: int) -> None:
        self.regions_count = len(self.regions)
        self.queries_count = len(self.queries)
        all_pos = [p for ps in self.regions.values() for p in ps]
        if all_pos:
            self.best_pos = min(all_pos)
            self.avg_pos = round(sum(all_pos) / len(all_pos), 1)
        self.top3_count = sum(1 for p in all_pos if p <= 3)

        score = 0.0
        score += self.regions_count * 3.0                     # присутствие в городах
        score += self.queries_count * 1.0                     # широта покрытия запросов
        if all_pos:
            score += ((depth - self.avg_pos) / depth) * 10.0  # близость к топу
        score += self.top3_count * 2.0
        score += STRUCTURE_SCORE.get(self.structure, 1.0)     # предпочтение «отдельных страниц»
        self.score = round(score, 2)


def aggregate(items: list[SerpItem], cfg: PipelineConfig,
              pages_info: dict | None = None) -> list[Candidate]:
    pages_info = pages_info or {}
    by_domain: dict[str, Candidate] = {}

    best_seen: dict[str, int] = {}   # domain -> позиция лучшего url
    for it in items:
        if not it.domain:
            continue
        cand = by_domain.setdefault(it.domain, Candidate(domain=it.domain))
        cand.regions.setdefault(it.region, []).append(it.position)
        # позиция и адрес по каждому запросу внутри города — для карточки в HTML
        rq = cand.region_queries.setdefault(it.region, {})
        prev_v = rq.get(it.query)
        if prev_v is None or it.position < prev_v.get("pos", 999):
            rq[it.query] = {"pos": it.position, "url": it.url}
        prev = cand.queries.get(it.query)
        if prev is None or it.position < prev:
            cand.queries[it.query] = it.position
            cand.query_urls[it.query] = it.url
        # url с лучшей позицией — прямая ссылка для ручной проверки
        if it.domain not in best_seen or it.position < best_seen[it.domain]:
            best_seen[it.domain] = it.position
            cand.best_url = it.url
        if it.title and not cand.title:
            cand.title = it.title
        if len(cand.sample_urls) < 6 and it.url not in cand.sample_urls:
            cand.sample_urls.append(it.url)

    for domain, cand in by_domain.items():
        info = pages_info.get(domain) or pages_info.get(domain.replace("www.", "")) or {}
        cand.structure = info.get("structure", "unknown")
        cand.structure_note = info.get("note", "")
        if info.get("title") and not cand.title:
            cand.title = info["title"]
        if info.get("sample_urls"):
            cand.sample_urls = list(dict.fromkeys(info["sample_urls"] + cand.sample_urls))[:6]
        cand.finalize(cfg.depth)

    ranked = sorted(by_domain.values(), key=lambda c: (-c.score, c.domain))
    return ranked


def check_min_competitors(ranked: list[Candidate], cfg: PipelineConfig) -> list[str]:
    """Предупреждения, если кандидатов меньше минимума."""
    warns: list[str] = []
    if len(ranked) < cfg.min_competitors:
        warns.append(
            f"Кандидатов только {len(ranked)} при минимуме {cfg.min_competitors}. "
            "Увеличьте depth в config/pipeline.json, добавьте запросы в "
            "config/queries.txt или смените источник на более надёжный "
            "(xmlriver/yandex_cloud)."
        )
    return warns
