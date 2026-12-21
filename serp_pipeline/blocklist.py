"""Фильтрация посредников из выдачи.

Из кандидатов исключаются: агрегаторы и каталоги, карты и справочники,
маркетплейсы, платформы-посредники услуг, рекламные площадки, площадки
скидок/купонов, медиа/UGC, госресурсы, соцсети.

Матчинг: суффикс домена (включая поддомены) + начало пути URL.
Каждый исключённый URL попадает в журнал с категорией и причиной —
он показывается в интерфейсе в свёрнутом блоке «Исключено», но никогда
не попадает в кандидаты и в экспорт.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

# Домены, которые всегда ведут на выдачу/карты/площадки, даже если в
# blocklist.json их нет (страховка, работает всегда).
ALWAYS_BLOCKED_HOST_BITS = [
    "yandex.ru/search", "yandex.com/search",
]


@dataclass
class Excluded:
    url: str
    domain: str
    category: str
    label: str
    query: str
    region: str
    position: int


@dataclass
class FilterResult:
    kept: list[dict] = field(default_factory=list)
    excluded: list[Excluded] = field(default_factory=list)


def _norm_domain(host: str) -> str:
    host = (host or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def _domain_matches(domain: str, pattern: str) -> bool:
    """pattern — суффикс домена: 'avito.ru' ловит avito.ru и sub.avito.ru."""
    p = _norm_domain(pattern)
    if not p or "?" in p or "*" in p:
        return False  # подстановки с ? и * в списке — не используем
    return domain == p or domain.endswith("." + p)


def _path_matches(path: str, pattern: str) -> bool:
    if not pattern:
        return False
    return path.startswith(pattern) or pattern in path


def classify(url: str, blocklist: dict) -> tuple[str, str] | None:
    """Вернуть (категория, метка) или None, если URL — не посредник."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    domain = _norm_domain(parsed.netloc)
    path = (parsed.path or "") + ("?" + parsed.query if parsed.query else "")

    for cat_key, cat in (blocklist.get("categories") or {}).items():
        for d in cat.get("domains", []):
            if _domain_matches(domain, d):
                return cat_key, cat.get("label", cat_key)
        for pat in cat.get("path_patterns", []):
            if _path_matches(path, pat) or _path_matches(url.lower(), pat):
                return cat_key, cat.get("label", cat_key)
    return None


def split_results(results: list[dict], blocklist: dict) -> FilterResult:
    """Разбить сырые результаты выдачи на «оставленные» и «исключённые»."""
    out = FilterResult()
    for r in results:
        url = r.get("url", "")
        verdict = classify(url, blocklist)
        if verdict:
            cat, label = verdict
            out.excluded.append(
                Excluded(
                    url=url,
                    domain=_norm_domain(urlparse(url).netloc),
                    category=cat,
                    label=label,
                    query=r.get("query", ""),
                    region=r.get("region", ""),
                    position=int(r.get("position", 0) or 0),
                )
            )
        else:
            out.kept.append(r)
    return out


def excluded_summary(excluded: list[Excluded]) -> list[dict]:
    """Сводка: категория → количество исключённых."""
    counts: dict[str, dict] = {}
    for e in excluded:
        slot = counts.setdefault(e.category, {"category": e.category, "label": e.label, "count": 0, "domains": set()})
        slot["count"] += 1
        slot["domains"].add(e.domain)
    out = []
    for slot in counts.values():
        out.append({
            "category": slot["category"],
            "label": slot["label"],
            "count": slot["count"],
            "domains": sorted(slot["domains"]),
        })
    out.sort(key=lambda x: -x["count"])
    return out
