"""Сбор выдачи через XMLRiver (Яндекс/Google) — платный, надёжный.

Нужны переменные окружения XMLRIVER_USER и XMLRIVER_KEY.
Цена ориентировочно ~25 ₽ за 1000 запросов (актуальный тариф — на xmlriver.com).

Движки:
  yandex — эндпоинт search_yandex/xml, регион через lr (код Яндекса);
  google — эндпоинт search/xml, гео через loc (id Google-региона из справочника
           XMLRiver, см. regions[].google_loc в конфиге), язык через lr=RU.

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


def have_keys() -> bool:
    return bool((os.environ.get("XMLRIVER_USER") or "").strip()
                and (os.environ.get("XMLRIVER_KEY") or "").strip())


def _strip_cdata(s: str) -> str:
    s = s.strip()
    if s.startswith("<![CDATA[") and s.endswith("]]>"):
        s = s[9:-3]
    return re.sub(r"<[^>]+>", "", s).strip()


def _strip_multi(raw: list[str]) -> list[str]:
    return [_strip_cdata(x) for x in raw]


def _fetch_page(endpoint: str, params: dict, retries: int) -> list[tuple[str, str]] | None:
    """Одна страница выдачи. None = не удалось получить (НЕ «пусто в выдаче»)."""
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    url = f"{endpoint}?{qs}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "serp-pipeline/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            time.sleep(2 * (attempt + 1))
            continue
        if "закончились деньги" in body:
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


def fetch(cfg: PipelineConfig, engine: str = "yandex",
          only: list[dict] | None = None) -> tuple[list[SerpItem], SourceReport]:
    """Сбор через XMLRiver.

    engine: "yandex" | "google".
    only: список {"query", "region"} — если задан, собираем только эти пары
    (используется фолбэком режима auto).
    """
    report = SourceReport(source=f"xmlriver_{engine}")
    if not have_keys():
        report.ok = False
        report.notes.append(
            "XMLRiver: не заданы XMLRIVER_USER / XMLRIVER_KEY — сбор невозможен."
        )
        return [], report

    user = os.environ["XMLRIVER_USER"].strip()
    key = os.environ["XMLRIVER_KEY"].strip()
    groupby = int(cfg.xmlriver.get("groupby", 10))
    retries = int(cfg.xmlriver.get("max_retries", 4))

    if engine == "google":
        endpoint = cfg.xmlriver.get("google_endpoint", "http://xmlriver.com/search/xml")
        lang = cfg.xmlriver.get("google_lr", "RU")           # для Google lr = ЯЗЫК
        google_domain = cfg.xmlriver.get("google_domain")    # id домена Google (опц.)
    else:
        endpoint = cfg.xmlriver.get("endpoint", "http://xmlriver.com/search_yandex/xml")
        lang = None
        google_domain = None

    if only:
        pairs = [(f["query"], f["region"]) for f in only]
    else:
        pairs = [(q, r.id) for r in cfg.regions for q in cfg.queries]

    items: list[SerpItem] = []
    for query, region_id in pairs:
        region = cfg.region_by_id(region_id)
        if region is None:
            report.fetch_failed.append(
                {"query": query, "region": region_id, "reason": "unknown_region"})
            continue
        if engine == "google":
            geo = {"loc": getattr(region, "google_loc", None), "lr": lang,
                   "domain": google_domain}
        else:
            geo = {"lr": region.lr}

        pages = max(1, (cfg.depth + groupby - 1) // groupby)
        got_page = False
        for p in range(pages):
            params = {"user": user, "key": key, "query": query,
                      "groupby": groupby, "page": p, **geo}
            res = _fetch_page(endpoint, params, retries)
            if res is None:
                report.fetch_failed.append(
                    {"query": query, "region": region_id,
                     "reason": f"{engine}_failed_after_retries", "engine": engine}
                )
                break
            got_page = True
            for i, (u, t) in enumerate(res):
                pos = p * groupby + i + 1
                if pos > cfg.depth:
                    break
                items.append(SerpItem(query=query, region=region_id, position=pos,
                                      url=u, title=t, engine=engine))
            time.sleep(0.2)
        if got_page:
            report.fetched += 1

    if engine == "google" and any(getattr(r, "google_loc", None) is None for r in cfg.regions):
        report.notes.append(
            "XMLRiver Google: у некоторых регионов не задан google_loc "
            "(id Google-региона из справочника xmlriver.com) — выдача для них "
            "может быть не привязана к городу."
        )
    report.ok = bool(items) or not report.fetch_failed
    return normalize_items(items), report
