"""Сбор выдачи через Yandex Cloud Search API — официальный, надёжный.

Нужны переменные окружения YANDEX_API_KEY (API-ключ сервисного аккаунта)
и YANDEX_FOLDER_ID. Сервисный аккаунт должен иметь роль
search-api.user (или search-api.webSearch.user — см. актуальную документацию
Яндекса: https://yandex.cloud/ru/docs/search-api/).

Ответ — JSON; парсим органические результаты первой страницы.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request

from ..config import PipelineConfig
from .base import SourceReport, SerpItem, normalize_items


def _have_keys() -> bool:
    return bool((os.environ.get("YANDEX_API_KEY") or "").strip()
                and (os.environ.get("YANDEX_FOLDER_ID") or "").strip())


def _search(query: str, folder_id: str, api_key: str, timeout: int = 30) -> list[dict]:
    """Один POST к Search API. Возвращает список organic-результатов."""
    payload = json.dumps({"folderId": folder_id, "query": query}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.search.cloud.yandex.net/v1/search",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Api-Key {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))

    organic: list[dict] = []
    for grouping in data.get("groupings", []):
        for res in grouping.get("searchResults", []):
            url = res.get("url") or res.get("urlopen") or ""
            if not url:
                continue
            title = res.get("title", "")
            if isinstance(title, dict):
                title = title.get("text", "")
            if isinstance(title, list):
                title = "".join(t.get("text", "") if isinstance(t, dict) else str(t) for t in title)
            organic.append({"url": url, "title": str(title)})
    return organic


def fetch(cfg: PipelineConfig) -> tuple[list[SerpItem], SourceReport]:
    report = SourceReport(source="yandex_cloud")
    if not _have_keys():
        report.ok = False
        report.notes.append(
            "Yandex Cloud Search API: не заданы YANDEX_API_KEY / YANDEX_FOLDER_ID — сбор невозможен."
        )
        return [], report

    api_key = os.environ["YANDEX_API_KEY"].strip()
    folder_id = os.environ["YANDEX_FOLDER_ID"].strip()

    items: list[SerpItem] = []
    for region in cfg.regions:
        for query in cfg.queries:
            try:
                results = _search(query, folder_id, api_key)
            except Exception as exc:  # noqa: BLE001
                report.fetch_failed.append(
                    {"query": query, "region": region.id,
                     "reason": f"{type(exc).__name__}: {exc}"}
                )
                time.sleep(1.0)
                continue
            if not results:
                report.fetch_failed.append(
                    {"query": query, "region": region.id, "reason": "empty_response"}
                )
                continue
            for i, r in enumerate(results[: cfg.depth]):
                items.append(SerpItem(query=query, region=region.id, position=i + 1,
                                      url=r["url"], title=r.get("title", "")))
            report.fetched += 1
            time.sleep(0.3)

    # NB: региональность Search API задаётся иначе, чем lr, — результаты
    # могут быть общими для всех городов; это честно отражается в notes.
    report.notes.append(
        "Yandex Cloud Search API: lr-регион не передаётся напрямую — выдача "
        "может не различаться по городам. Для строгой региональности используйте XMLRiver (lr)."
    )
    report.ok = bool(items)
    return normalize_items(items), report
