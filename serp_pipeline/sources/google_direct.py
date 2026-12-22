"""Сбор выдачи Google напрямую с google.com/search (без ключей).

Зачем: резерв, когда Яндекс отдаёт CAPTCHA/блок прямого съёма — в режиме
`auto` этот источник закрывает проваленные запросы. Работает на стандартной
библиотеке (внутренние возможности HTTP пайплайна), без браузера.

География: параметр `gl` берётся из country региона (by/ru) — это уровень
СТРАНЫ, не города. Городской срез Google (UULE) здесь не формируется:
честно пишем это в notes.

Антибот: пул User-Agent, Accept-Language ru, честная детализация ошибок
(captcha / blocked / empty) — без тихих подстановок.
"""
from __future__ import annotations

import random
import re
import time
import urllib.parse
import urllib.request
from urllib.parse import urlparse

from ..config import PipelineConfig
from .base import SourceReport, SerpItem, normalize_items

_UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]

_H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
_A_HREF_RE = re.compile(r'<a[^>]+href="([^"]+)"')
_TAG_RE = re.compile(r"<[^>]+>")

# Внутренние домены Google — не конкуренты (фильтр медиа — забота blocklist)
_GOOGLE_HOSTS = ("google.com", "google.ru", "google.by", "googleapis.com", "gstatic.com")


def _unwrap_google_url(href: str) -> str:
    """Развернуть редирект /url?q=https://...&sa=U в прямую ссылку."""
    if href.startswith("/url?") or href.startswith("https://www.google.com/url?"):
        path = href.split("google.com", 1)[-1] if "google.com" in href else href
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
        target = (qs.get("q") or qs.get("url") or [""])[0]
        if target.startswith("http"):
            return target
        return ""
    return href


def _is_google_internal(host: str) -> bool:
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    return any(host == g or host.endswith("." + g) for g in _GOOGLE_HOSTS)


def parse_google(html: str, query: str, region: str, depth: int) -> list[SerpItem]:
    """Разбор органики Google: результат — <a href><h3>Title</h3></a>."""
    items: list[SerpItem] = []
    seen: set[str] = set()
    for m in _H3_RE.finditer(html):
        if len(items) >= depth:
            break
        title = _TAG_RE.sub("", m.group(1)).strip()
        if not title:
            continue
        # ближайший anchor перед <h3>
        window = html[max(0, m.start() - 3000):m.start()]
        anchors = _A_HREF_RE.findall(window)
        if not anchors:
            continue
        url = _unwrap_google_url(anchors[-1])
        if not url.startswith("http"):
            continue
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if not host or _is_google_internal(host) or host in seen:
            continue
        seen.add(host)
        items.append(SerpItem(query=query, region=region, position=len(items) + 1,
                              url=url, title=title, domain=host, engine="google"))
    return items


def _http_get(url: str, timeout: int = 25) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(_UA_POOL),
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Referer": "https://www.google.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.geturl(), resp.read().decode("utf-8", "replace")


def _detect_failure(status: int, final_url: str, html: str) -> str:
    low = html.lower()
    if "/sorry/" in final_url or "detected unusual traffic" in low \
            or "наши системы обнаружили" in low or "our systems have detected" in low:
        return "captcha"
    if status >= 400:
        return f"http_{status}"
    return ""


def fetch(cfg: PipelineConfig,
          only: list[dict] | None = None) -> tuple[list[SerpItem], SourceReport]:
    """Сбор выдачи Google.

    only — список {"query", "region"}: если задан, собираем только эти пары
    (режим фолбэка, когда Яндекс не дал выдачу).
    """
    report = SourceReport(source="google_direct")

    pairs: list[tuple[str, str, str]] = []  # (query, region_id, gl)
    if only:
        for f in only:
            region = cfg.region_by_id(f["region"])
            gl = (region.country or "ru").lower() if region else "ru"
            pairs.append((f["query"], f["region"], gl))
    else:
        for region in cfg.regions:
            gl = (region.country or "ru").lower()
            for query in cfg.queries:
                pairs.append((query, region.id, gl))

    if pairs and not only:
        report.notes.append(
            "Google: гео задаётся на уровне страны (gl=by/ru) — городской срез "
            "не формируется; для городской точности используйте XMLRiver (lr/loc)."
        )

    delay = float(cfg.direct.get("delay_sec", 2.0))
    items: list[SerpItem] = []
    for query, region_id, gl in pairs:
        pages = max(1, (cfg.depth + 9) // 10)
        got = False
        reason = ""
        for p in range(pages):
            url = ("https://www.google.com/search?q=" + urllib.parse.quote(query)
                   + f"&hl=ru&gl={gl}&num=10&start={p * 10}")
            try:
                status, final_url, html = _http_get(url)
            except Exception as exc:  # noqa: BLE001
                reason = f"error:{type(exc).__name__}"
                break
            reason = _detect_failure(status, final_url, html)
            if reason:
                break
            page_items = parse_google(html, query, region_id, cfg.depth)
            if not page_items and p == 0:
                reason = "empty_or_blocked"
                break
            # склеиваем с учётом глубины и дедупликации по домену
            have = {it.domain for it in items
                    if it.query == query and it.region == region_id}
            for it in page_items:
                if it.domain in have or it.position + p * 10 > cfg.depth:
                    continue
                it.position = sum(1 for x in items
                                  if x.query == query and x.region == region_id) + 1
                items.append(it)
                have.add(it.domain)
            got = True
            if len([x for x in items if x.query == query and x.region == region_id]) >= cfg.depth:
                break
            time.sleep(delay)
        if got:
            report.fetched += 1
        else:
            report.fetch_failed.append(
                {"query": query, "region": region_id, "reason": reason or "unknown",
                 "engine": "google"}
            )
        time.sleep(delay)

    report.ok = bool(items) or not report.fetch_failed
    if report.fetch_failed:
        report.notes.append(
            f"Google direct: не получено {len(report.fetch_failed)} запрос(ов) — "
            "см. fetch_failed (captcha/блок честно фиксируются)."
        )
    return normalize_items(items), report
