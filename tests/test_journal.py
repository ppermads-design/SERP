"""Смоук-тест журнала: run.json, каталог тем, сводка страниц."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serp_pipeline import journal  # noqa: E402


def test_run_json_merge():
    tmp = Path(tempfile.mkdtemp())
    topic = tmp / "2026-12-24_волосковая-техника"
    journal.update_run(topic, **journal.run_payload(
        owner="Виталий", role="user", topic="волосковая техника", started=time.time(),
        source="auto(xmlriver_yandex)", engines={"yandex": 156},
        queries=["волосковый перманент бровей"], regions=[{"id": "brest", "name": "Брест", "lr": 153}],
        budget_used=23, budget_limit=50,
        counts={"raw": 156, "excluded": 36, "candidates": 33}, is_demo=False,
    ))
    data = json.loads((topic / "run.json").read_text(encoding="utf-8"))
    assert data["owner"] == "Виталий"
    assert data["budget"] == {"used": 23, "limit": 50, "cost_rub": 0.58}, data["budget"]
    assert data["counts"]["candidates"] == 33
    assert data["is_demo"] is False

    # второй шаг (экспорт) дописывает, а не затирает
    journal.update_run(topic, selection={"count": 13, "domains": ["a.ru"], "files": ["selection.md"]})
    data = json.loads((topic / "run.json").read_text(encoding="utf-8"))
    assert data["selection"]["count"] == 13
    assert data["owner"] == "Виталий", "верхние поля затёрты при обновлении"
    assert data["budget"]["used"] == 23, "бюджет потерян при обновлении"
    print("✅ test_run_json_merge")


def test_index_and_pages_summary():
    tmp = Path(tempfile.mkdtemp())
    for name, owner, used in (("2026-12-24_тема-а", "Виталий", 23), ("2026-12-25_тема-б", "Оля", 17)):
        journal.update_run(tmp / name, **journal.run_payload(
            owner=owner, role="user", topic=name[11:], started=time.time(),
            source="auto(xmlriver_yandex)", engines={"yandex": 100}, queries=["q"],
            regions=[], budget_used=used, budget_limit=50,
            counts={"raw": 100, "excluded": 10, "candidates": 30}, is_demo=False,
        ))
    index = journal.build_index(tmp / "2026-12-24_тема-а")   # передали папку темы
    text = index.read_text(encoding="utf-8")
    assert index.name == "index.md" and index.parent == tmp, index
    assert "Тем: **2**" in text
    assert "Виталий" in text and "Оля" in text
    assert "40" in text, "суммарный бюджет обращений не сложился"

    summary = journal.pages_summary({"pages_dir": "H:/SERP-страницы/x", "pages": [
        {"domain": "a.ru", "url": "https://a.ru/", "status": "ok", "words": 700, "bytes": 1000},
        {"domain": "b.ru", "url": "https://b.ru/", "status": "failed", "reason": "HTTP 401"},
        {"domain": "vk.com", "url": "https://vk.com/", "status": "skipped"},
    ]})
    assert summary["ok"] == 1 and summary["failed"] == 1 and summary["skipped"] == 1
    assert summary["words"] == 700 and summary["dir"].startswith("H:/")
    assert summary["items"][1]["reason"] == "HTTP 401"
    print("✅ test_index_and_pages_summary")


if __name__ == "__main__":
    test_run_json_merge()
    test_index_and_pages_summary()
    print("Все тесты журнала прошли.")
