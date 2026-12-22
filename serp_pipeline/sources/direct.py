"""Прямой съём выдачи с yandex.ru (без ключей, нестабильно).

Реальность: с серверной инфраструктуры Яндекс отдаёт CAPTCHA или блок.
Модуль не притворяется, что всё хорошо: каждый неудачный запрос
регистрируется в fetch_failed с причиной (captcha/blocked/http_xxx),
и сбор идёт дальше. Для надёжного съёма используйте xmlriver или
yandex_cloud — см. README.
"""
from __future__ import annotations

import gzip
import io
import random
import re
import time
import urllib.parse
import urllib.request

from ..config import PipelineConfig
from .base import SourceReport, SerpItem, normalize_items

_UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]

# Органические результаты в HTML Яндекса: <li class="serp-item ..."> ... <a href="...">title</a>
_ITEM_RE = re.compile(r'<li[^>]*class="[^"]*serp-item[^"]*"[^>]*>(.*?)</li>', re.S)
_URL_RE = re.compile(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', re.S)
_TITLE_RE = re.compile(r'<h2[^>]*>(.*?)</h2>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _http_get(url: str, timeout: int = 25) -> tuple[int, str, str]:
    """Вернуть (status, final_url, body)."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": random.choice(_UA_POOL),
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ru-RU,ru;q=0.9",
            "Accept-Encoding": "gzip",
            "Referer": "https://yandex.ru/",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            except OSError:
                pass
        return resp.status, resp.geturl(), raw.decode("utf-8", "replace")


def _parse_organic(html: str, query: str, region: str, depth: int) -> list[SerpItem]:
    items: list[SerpItem] = []
    seen: set[str] = set()
    for block in _ITEM_RE.findall(html):
        if len(items) >= depth:
            break
        m_url = _URL_RE.search(block)
        if not m_url:
            continue
        url = m_url.group(1)
        # пропускаем внутренние ссылки Яндекса (реклама, редиректы)
        if "yandex." in url and "/search/" in url:
            continue
        host = re.sub(r"^www\.", "", urllib.parse.urlparse(url).netloc.lower())
        if not host or host in seen:
            continue
        seen.add(host)
        m_title = _TITLE_RE.search(block)
        title = ""
        if m_title:
            title = _TAG_RE.sub("", m_title.group(1)).strip()
        items.append(SerpItem(query=query, region=region, position=len(items) + 1,
                              url=url, title=title, domain=host))
    return items


def fetch(cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    report = SourceReport(source="direct")
    items: list[SerpItem] = []
    delay = float(cfg.direct.get("delay_sec", 2.0))
    retries = int(cfg.direct.get("max_retries", 3))

    for region in cfg.regions:
        for query in cfg.queries:
            url = ("https://yandex.ru/search/?text="
                   + urllib.parse.quote(query)
                   + f"&lr={region.lr}&p=0")
            got: list[SerpItem] | None = None
            reason = ""
            for attempt in range(retries):
                try:
                    status, final_url, html = _http_get(url)
                    low = html.lower()
                    if "captcha" in low or "проверка, что вы не робот" in low:
                        reason = "captcha"
                    elif status >= 400:
                        reason = f"http_{status}"
                    elif 'class="serp-item' not in html:
                        reason = "empty_or_blocked"
                    else:
                        got = _parse_organic(html, query, region.id, cfg.depth)
                        if got:
                            break
                        reason = "no_organic_parsed"
                except Exception as exc:  # noqa: BLE001 — честно фиксируем причину
                    reason = f"error:{type(exc).__name__}"
                time.sleep(delay * (attempt + 1) + random.uniform(0, 0.5))

            if got:
                items.extend(got)
                report.fetched += 1
            else:
                report.fetch_failed.append(
                    {"query": query, "region": region.id, "reason": reason or "unknown"}
                )
            time.sleep(delay)

    if report.fetch_failed:
        report.ok = bool(items)
        report.notes.append(
            f"Прямой съём: {len(report.fetch_failed)} из "
            f"{len(report.fetch_failed) + report.fetched} запросов не получено "
            "(см. fetch_failed). Для стабильного сбора — XMLRIVER_* или YANDEX_API_KEY."
        )
    for it in items:
        it.engine = "yandex"
    return normalize_items(items), report
