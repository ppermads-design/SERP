"""Анализ структуры публикации страниц конкурента.

Ответ на вопрос заказчика: «как конкуренты делают свои страницы —
всё на главной, лендинг или хабовая структура?» Предпочитаются сайты,
которые создают ОТДЕЛЬНЫЕ страницы под запросы.

Источники данных о структуре:
  1. Фикстуры (demo_pages.json) — в demo-режиме и как заранее собранный срез.
  2. Сигнал из самой выдачи — какие URL домена встретились по запросам
     (главная vs глубокие страницы разных разделов).
  3. Живой fetch (--page-fetch): HTTP-запрос главной, разбор title/h1.

Классы:
  separate  — в выдаче глубокие URL с разными путями под разные запросы
              (сайт делает отдельные посадочные/опорные страницы);
  hub       — глубокие URL, но в основном один раздел (/blog, /uslugi…);
  homepage  — по запросам фигурирует только главная;
  unknown   — сигналов мало.
"""
from __future__ import annotations

import re
import time
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlparse

from .config import PipelineConfig
from .sources.base import SerpItem

_HUB_HINTS = ("/blog/", "/news/", "/stati", "/articles/", "/journal/",
              "/uslugi/", "/services/", "/portfolio/", "/projects/",
              "/portfolio", "/projects", "/category/", "/rubriki/")


class _TitleH1Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self._in_h1 = False
        self.title = ""
        self.h1 = ""

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        elif tag == "h1":
            self._in_h1 = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "h1":
            self._in_h1 = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif self._in_h1:
            self.h1 += data


def _norm_path(url: str) -> str:
    try:
        p = urlparse(url)
    except ValueError:
        return ""
    path = p.path.rstrip("/")
    return path or "/"


def classify_from_serp(domain: str, items: list[SerpItem]) -> tuple[str, str, list[str]]:
    """Классификация по сигналу выдачи: (structure, note, sample_urls)."""
    paths = []
    urls = []
    for it in items:
        if it.domain != domain:
            continue
        u = it.url
        if u not in urls:
            urls.append(u)
        paths.append(_norm_path(u))

    deep = [p for p in paths if p != "/"]
    if not deep:
        return ("homepage",
                "По всем запросам в выдаче фигурирует только главная — "
                "сайт не раздаёт трафик на отдельные посадочные.",
                urls[:6])
    distinct = set(deep)
    if len(distinct) >= 3:
        return ("separate",
                f"В выдаче {len(distinct)} разных глубоких адресов — сайт создаёт "
                "отдельные страницы под запросы (предпочтительный тип).",
                urls[:6])
    hub_like = [p for p in distinct if any(h in p for h in _HUB_HINTS)]
    if hub_like:
        return ("hub",
                "Трафик идёт в один раздел (хаб) — контент собран в рубриках, "
                "а не отдельной страницей под каждый запрос.",
                urls[:6])
    return ("unknown",
            "Мало данных в выдачи для классификации структуры.",
            urls[:6])


def fetch_homepage(domain: str, timeout: int = 8) -> dict | None:
    """Живой запрос главной: title/h1. None = не удалось (честно)."""
    url = f"https://{domain}/"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status >= 400:
                return None
            body = resp.read(300_000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None
    parser = _TitleH1Parser()
    try:
        parser.feed(body)
    except Exception:  # noqa: BLE001
        return None
    return {"title": parser.title.strip()[:200], "h1": parser.h1.strip()[:200]}


def build_pages_info(items: list[SerpItem], cfg: PipelineConfig,
                     fixture: dict | None = None,
                     live_fetch: bool | None = None) -> dict:
    """Собрать {domain: {structure, note, title, h1, sample_urls}}.

    Приоритет: живой fetch (если включён) > фикстуры > классификация по выдаче.
    """
    fixture = fixture or {}
    by_domain: dict[str, list[SerpItem]] = {}
    for it in items:
        if it.domain:
            by_domain.setdefault(it.domain, []).append(it)

    do_live = live_fetch if live_fetch is not None else bool(cfg.page_fetch.get("enabled"))
    timeout = int(cfg.page_fetch.get("timeout_sec", 8))
    delay = float(cfg.page_fetch.get("delay_sec", 0.4))

    info: dict[str, dict] = {}
    for domain, d_items in by_domain.items():
        structure, note, sample = classify_from_serp(domain, d_items)
        fx = fixture.get(domain) or fixture.get("www." + domain) or {}
        if fx:
            structure = fx.get("structure", structure)
            note = fx.get("note", note)
            sample = fx.get("sample_urls") or sample
        entry = {
            "structure": structure,
            "note": note,
            "title": fx.get("title", ""),
            "h1": fx.get("h1", ""),
            "sample_urls": sample,
        }
        if do_live:
            live = fetch_homepage(domain, timeout=timeout)
            if live:
                entry["title"] = live.get("title") or entry["title"]
                entry["h1"] = live.get("h1") or entry["h1"]
            time.sleep(delay)
        info[domain] = entry
    return info
