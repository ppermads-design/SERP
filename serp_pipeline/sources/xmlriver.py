"""Сбор выдачи через XMLRiver (Яндекс/Google) — платный, надёжный.

Нужны переменные окружения XMLRIVER_USER и XMLRIVER_KEY.
Цена ориентировочно ~25 ₽ за 1000 запросов (актуальный тариф — на xmlriver.com).

Особенность сервиса (взято из анализа seo-factory-starter): штатный ответ
<error code="500">Выполните перезапрос</error> — это просьба повторить,
а не отказ. Здесь есть ретрай; при неудаче запрос честно уходит в
fetch_failed, а не в выдачу «пусто».
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse
import urllib.request

from ..config import PipelineConfig
from .base import SourceReport, SerpItem, normalize_items

_ERR_RE = re.compile(r'<error code="(\d+)">(.*?)</error>', re.S)
_URL_RE = re.compile(r"<url>(.*?)</url>", re.S)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)


def _have_keys() -> bool:
    return bool((os.environ.get("XMLRIVER_USER") or "").strip()
                and (os.environ.get("XMLRIVER_KEY") or "").strip())


def _strip_cdata(s: str) -> str:
    s = s.strip()
    if s.startswith("<![CDATA[") and s.endswith("]]>"):
        s = s[9:-3]
    return re.sub(r"<[^>]+>", "", s).strip()


def _fetch_page(endpoint: str, user: str, key: str, query: str, lr: int,
                page: int, groupby: int, retries: int) -> list[tuple[str, str]] | None:
    """Одна страница выдачи. None = не удалось получить (НЕ «пусто в выдаче»)."""
    q = urllib.parse.quote(query)
    geo = f"&lr={lr}" if lr else ""
    url = f"{endpoint}?user={user}&key={key}&query={q}&groupby={groupby}{geo}&page={page}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "serp-pipeline/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            time.sleep(2 * (attempt + 1))
            continue
        if "закончились деньги" in body or "недостаточно" in body.lower() and "средств" in body.lower():
            raise RuntimeError("На счету XMLRiver закончились деньги — остановка.")
        err = _ERR_RE.search(body)
        if err:
            # 500 = «выполните перезапрос», это не отказ
            time.sleep(3 * (attempt + 1))
            continue
        urls = _strip_multi(_URL_RE.findall(body))
        titles = _strip_multi(_TITLE_RE.findall(body))
        out: list[tuple[str, str]] = []
        for i, u in enumerate(urls):
            t = titles[i] if i < len(titles) else ""
            out.append((u, t))
        return out
    return None


def _strip_multi(raw: list[str]) -> list[str]:
    return [_strip_cdata(x) for x in raw]


def fetch(cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    report = SourceReport(source="xmlriver")
    if not _have_keys():
        report.ok = False
        report.notes.append(
            "XMLRiver: не заданы XMLRIVER_USER / XMLRIVER_KEY — сбор невозможен."
        )
        return [], report

    user = os.environ["XMLRIVER_USER"].strip()
    key = os.environ["XMLRIVER_KEY"].strip()
    endpoint = cfg.xmlriver.get("endpoint", "http://xmlriver.com/search_yandex/xml")
    groupby = int(cfg.xmlriver.get("groupby", 10))
    retries = int(cfg.xmlriver.get("max_retries", 4))

    items: list[SerpItem] = []
    for region in cfg.regions:
        for query in cfg.queries:
            pages = max(1, (cfg.depth + groupby - 1) // groupby)
            got_page = False
            for p in range(pages):
                res = _fetch_page(endpoint, user, key, query, region.lr, p, groupby, retries)
                if res is None:
                    report.fetch_failed.append(
                        {"query": query, "region": region.id, "reason": "xmlriver_failed_after_retries"}
                    )
                    break
                got_page = True
                for i, (u, t) in enumerate(res):
                    pos = p * groupby + i + 1
                    if pos > cfg.depth:
                        break
                    items.append(SerpItem(query=query, region=region.id, position=pos,
                                          url=u, title=t))
                time.sleep(0.2)
            if got_page:
                report.fetched += 1
    report.ok = bool(items) or not report.fetch_failed
    return normalize_items(items), report
