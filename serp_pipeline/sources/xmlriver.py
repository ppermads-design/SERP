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

Бюджет обращений: жёсткий лимит `xmlriver.max_requests` (по умолчанию 50)
на прогон. Каждый HTTP-запрос, включая ретраи, — одно обращение. При
исчерпании лимита оставшиеся запросы помечаются `budget_limit_N` в
fetch_failed (не «пустая выдача»), частично собранные пары сохраняются.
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


class BudgetExhausted(Exception):
    """Лимит обращений XMLRiver исчерпан (см. xmlriver.max_requests)."""


def new_budget(cfg: PipelineConfig) -> dict:
    """Счётчик обращений на прогон.

    max > 0 — лимит; max == 0 — без лимита. Один слот = один HTTP-запрос
    (включая повторные попытки). Бюджет общий между движками yandex/google,
    если передаётся один и тот же объект (режим auto).
    """
    try:
        mx = int(cfg.xmlriver.get("max_requests", 50))
    except (TypeError, ValueError):
        mx = 50
    return {"max": max(0, mx), "used": 0}


def _exhausted(budget: dict | None) -> bool:
    return bool(budget and budget["max"] > 0 and budget["used"] >= budget["max"])


def _take(budget: dict | None) -> None:
    """Взять один слот; бросает BudgetExhausted при исчерпании лимита."""
    if budget is None:
        return
    if budget["max"] > 0 and budget["used"] >= budget["max"]:
        raise BudgetExhausted
    budget["used"] += 1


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


def _fetch_page(endpoint: str, params: dict, retries: int,
                budget: dict | None = None) -> list[tuple[str, str]] | None:
    """Одна страница выдачи. None = не удалось получить (НЕ «пусто в выдаче»).

    Каждая HTTP-попытка (включая ретраи) снимает слот бюджета обращений;
    при исчерпании — BudgetExhausted.
    """
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    url = f"{endpoint}?{qs}"
    for attempt in range(retries):
        _take(budget)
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
          only: list[dict] | None = None,
          budget: dict | None = None) -> tuple[list[SerpItem], SourceReport]:
    """Сбор через XMLRiver.

    engine: "yandex" | "google".
    only: список {"query", "region"} — если задан, собираем только эти пары
    (используется фолбэком режима auto).
    budget: общий счётчик обращений (см. new_budget); если None — создаётся
    свой на этот вызов с лимитом cfg.xmlriver.max_requests.
    """
    report = SourceReport(source=f"xmlriver_{engine}")
    if not have_keys():
        report.ok = False
        report.notes.append(
            "XMLRiver: не заданы XMLRIVER_USER / XMLRIVER_KEY — сбор невозможен."
        )
        return [], report

    if budget is None:
        budget = new_budget(cfg)
    limit = budget["max"]
    budget_failed = 0
    partial_pairs = 0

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
        # лимит исчерпан — оставшиеся пары честно помечаем, не трогая сеть
        if _exhausted(budget):
            report.fetch_failed.append(
                {"query": query, "region": region_id,
                 "reason": f"budget_limit_{limit}", "engine": engine})
            budget_failed += 1
            continue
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
            try:
                res = _fetch_page(endpoint, params, retries, budget)
            except BudgetExhausted:
                # лимит упал посреди пары: накопленное сохраняем,
                # пару помечаем только если данных нет вообще
                if not got_page:
                    report.fetch_failed.append(
                        {"query": query, "region": region_id,
                         "reason": f"budget_limit_{limit}", "engine": engine})
                    budget_failed += 1
                else:
                    partial_pairs += 1
                break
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

    if limit > 0:
        report.budget_used = int(budget["used"])
        report.budget_limit = int(limit)
        report.notes.append(
            f"Бюджет XMLRiver: {budget['used']}/{limit} обращений; "
            f"пар без данных из-за лимита: {budget_failed}"
            + (f", пар с неполной глубиной: {partial_pairs}" if partial_pairs else "")
            + ("" if budget_failed or partial_pairs else " (лимит не достигнут)")
        )

    if engine == "google" and any(getattr(r, "google_loc", None) is None for r in cfg.regions):
        report.notes.append(
            "XMLRiver Google: у некоторых регионов не задан google_loc "
            "(id Google-региона из справочника xmlriver.com) — выдача для них "
            "может быть не привязана к городу."
        )
    report.ok = bool(items) or not report.fetch_failed
    return normalize_items(items), report
