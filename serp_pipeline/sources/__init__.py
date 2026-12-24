"""Выбор источника выдачи по флагу --source.

Источники:
  demo          — офлайн-фикстуры (тесты, демонстрация)
  direct        — прямой съём Яндекса (риск CAPTCHA)
  google_direct — прямой съём Google (резерв при капче Яндекса)
  xmlriver      — платный API XMLRiver (движок --engine yandex|google)
  yandex_cloud  — Yandex Cloud Search API
  auto          — Яндекс (xmlriver при ключах, иначе direct), проваленные
                  запросы автоматически добираются Google
                  (xmlriver-google при ключах, иначе google_direct)
"""
from __future__ import annotations

from collections import Counter

from ..config import PipelineConfig
from .base import SourceReport, SerpItem

SOURCES = ("demo", "auto", "direct", "google_direct", "xmlriver", "yandex_cloud")


def fetch(source: str, cfg: PipelineConfig,
          engine: str = "yandex") -> tuple[list[SerpItem], SourceReport]:
    if source == "demo":
        from . import demo
        return demo.fetch(cfg)
    if source == "direct":
        from . import direct
        return direct.fetch(cfg)
    if source == "google_direct":
        from . import google_direct
        return google_direct.fetch(cfg)
    if source == "xmlriver":
        from . import xmlriver
        return xmlriver.fetch(cfg, engine=engine)
    if source == "yandex_cloud":
        from . import yandex_cloud
        return yandex_cloud.fetch(cfg)
    if source == "auto":
        return fetch_auto(cfg)
    raise ValueError(f"Неизвестный источник: {source}. Доступны: {', '.join(SOURCES)}")


def merge_fallback(primary_items: list[SerpItem], primary_report: SourceReport,
                   fallback_items: list[SerpItem], fallback_report: SourceReport,
                   primary_name: str, fallback_name: str
                   ) -> tuple[list[SerpItem], SourceReport]:
    """Склеить основной сбор с фолбэком по проваленным запросам.

    Пара (query, region), закрытая фолбэком, выбывает из fetch_failed.
    Источник каждого результата остаётся в SerpItem.engine.
    """
    fallback_pairs = {(i.query, i.region) for i in fallback_items}
    still: list[dict] = []
    closed = 0
    for f in primary_report.fetch_failed:
        if (f["query"], f["region"]) in fallback_pairs:
            closed += 1
        else:
            still.append(f)

    report = SourceReport(source=f"{primary_name}+{fallback_name}")
    report.ok = bool(primary_items or fallback_items)
    report.fetched = primary_report.fetched + fallback_report.fetched
    report.budget_used = primary_report.budget_used + fallback_report.budget_used
    report.budget_limit = max(primary_report.budget_limit, fallback_report.budget_limit)
    report.fetch_failed = still
    report.notes = list(primary_report.notes) + list(fallback_report.notes)
    if primary_report.fetch_failed:
        report.notes.append(
            f"Фолбэк: {primary_name} не дал {len(primary_report.fetch_failed)} "
            f"запрос(ов) → {fallback_name} закрыл {closed}, осталось без данных {len(still)}."
        )
    return primary_items + fallback_items, report


def fetch_auto(cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    """Яндекс-приоритет с автоматическим переходом на Google при провале."""
    from . import direct, google_direct, xmlriver

    # общий бюджет на весь прогон (якс + гугл-фолбэк), если ключи есть
    budget = xmlriver.new_budget(cfg) if xmlriver.have_keys() else None

    if xmlriver.have_keys():
        y_items, y_report = xmlriver.fetch(cfg, engine="yandex", budget=budget)
        y_name = "xmlriver_yandex"
    else:
        y_items, y_report = direct.fetch(cfg)
        y_name = "yandex_direct"

    if not y_report.fetch_failed:
        y_report.source = f"auto({y_name})"
        return y_items, y_report

    if xmlriver.have_keys():
        g_items, g_report = xmlriver.fetch(cfg, engine="google",
                                           only=y_report.fetch_failed,
                                           budget=budget)
        g_name = "xmlriver_google"
    else:
        g_items, g_report = google_direct.fetch(cfg, only=y_report.fetch_failed)
        g_name = "google_direct"

    items, report = merge_fallback(y_items, y_report, g_items, g_report,
                                   y_name, g_name)
    report.source = f"auto({y_name}→{g_name})"
    return items, report


def engines_summary(items: list[SerpItem]) -> dict:
    """Сводка по движкам: {yandex: 400, google: 240, ...}."""
    c = Counter(it.engine or "unknown" for it in items)
    return dict(c.most_common())
