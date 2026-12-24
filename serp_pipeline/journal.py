"""Журнал прогонов: паспорт темы (run.json) и общий каталог тем (index.md).

Идея: архитектура живёт в репозитории отдельно от результатов, а результаты —
каждая тема в своей папке `out/<дата>_<тема>/`. В папке лежит `run.json` —
кто, когда, что делал, сколько потратил. Общий каталог `out/index.md`
собирается из этих паспортов, руками его никто не правит (иначе два человека
и один файл = конфликт слияния).

Размер темы без страниц — сотни килобайт, поэтому её можно держать в git.
Сами страницы конкурентов (мегабайты) лежат вне репозитория (`H:/SERP-страницы`).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

RUN_FILE = "run.json"
INDEX_FILE = "index.md"
PAGES_SUMMARY = "pages.json"

TARIFF_RUB_PER_REQUEST = 0.025  # XMLRiver: ~25 ₽ / 1000 обращений


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _merge(old: dict, patch: dict) -> dict:
    """Глубокое слияние: вложенные словари дополняются, а не затираются."""
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(old.get(key), dict):
            old[key] = _merge(dict(old[key]), value)
        else:
            old[key] = value
    return old


def update_run(out_dir: str | Path, **patch) -> dict:
    """Обновить run.json в папке темы (создаст при необходимости)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / RUN_FILE
    data = _merge(_load(path), patch)
    data.setdefault("topic", out_dir.name)
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def run_payload(*, owner: str, role: str, topic: str, started: float,
                source: str, engines: dict, queries: list[str], regions: list[dict],
                budget_used: int, budget_limit: int, counts: dict,
                is_demo: bool, notes: list[str] | None = None) -> dict:
    """Собрать паспорт прогона для run.json."""
    finished = time.strftime("%Y-%m-%d %H:%M")
    return {
        "owner": owner or "—",
        "role": role or "—",
        "topic": topic,
        "session_at": finished,
        "duration_sec": round(time.time() - started, 1),
        "source": source,
        "engines": engines,
        "queries": queries,
        "regions": regions,
        "budget": {
            "used": budget_used,
            "limit": budget_limit,
            "cost_rub": round(budget_used * TARIFF_RUB_PER_REQUEST, 2),
        },
        "counts": counts,
        "is_demo": is_demo,
        "notes": notes or [],
    }


def pages_summary(pages_index: dict) -> dict:
    """Лёгкая сводка скачанных страниц — то, что уходит в git вместо файлов."""
    pages = pages_index.get("pages") or []
    ok = [p for p in pages if p.get("status") == "ok"]
    failed = [p for p in pages if p.get("status") == "failed"]
    skipped = [p for p in pages if p.get("status") == "skipped"]
    return {
        "at": time.strftime("%Y-%m-%d %H:%M"),
        "dir": pages_index.get("pages_dir", ""),
        "ok": len(ok),
        "failed": len(failed),
        "skipped": len(skipped),
        "words": sum(int(p.get("words") or 0) for p in ok),
        "items": [
            {
                "domain": p.get("domain", ""),
                "url": p.get("url", ""),
                "status": p.get("status", ""),
                "words": p.get("words", 0),
                "bytes": p.get("bytes", 0),
                "reason": p.get("reason", ""),
            }
            for p in pages
        ],
    }


def build_index(out_dir: str | Path) -> Path:
    """Собрать out/index.md из всех папок тем с run.json."""
    out_dir = Path(out_dir)
    # передали папку самой темы — каталог строим рядом с ней, а не внутри
    if (out_dir / RUN_FILE).exists():
        out_dir = out_dir.parent
    rows: list[dict] = []
    for run_file in sorted(out_dir.glob(f"*/{RUN_FILE}")):
        data = _load(run_file)
        if not data:
            continue
        budget = data.get("budget") or {}
        counts = data.get("counts") or {}
        selection = data.get("selection") or {}
        pages = data.get("pages") or {}
        rows.append({
            "dir": run_file.parent.name,
            "date": (data.get("session_at") or "")[:10],
            "topic": data.get("topic") or run_file.parent.name,
            "owner": data.get("owner") or "—",
            "role": data.get("role") or "—",
            "candidates": counts.get("candidates", 0),
            "selected": selection.get("count", 0),
            "pages": pages.get("ok", 0),
            "failed": pages.get("failed", 0),
            "used": budget.get("used", 0),
            "limit": budget.get("limit", 0),
            "cost": budget.get("cost_rub", 0),
            "demo": data.get("is_demo", False),
            "source": data.get("source", ""),
        })

    rows.sort(key=lambda r: (r["date"], r["dir"]), reverse=True)
    total_used = sum(r["used"] for r in rows)
    total_cost = round(sum(float(r["cost"] or 0) for r in rows), 2)
    total_pages = sum(r["pages"] for r in rows)

    lines = [
        "# Каталог тем",
        "",
        "Собирается автоматически из `run.json` в папках тем: "
        "`python3 -m serp_pipeline index --out out`.",
        "Страницы конкурентов лежат вне репозитория "
        "(путь у каждой темы в `pages.json`).",
        "",
        f"Тем: **{len(rows)}** · обращений XMLRiver: **{total_used}** "
        f"(≈ {total_cost} ₽) · страниц скачано: **{total_pages}**",
        "",
        "| Дата | Тема | Кто | Роль | Кандидатов | Выбрано | Страниц | Бюджет | Источник |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        demo = " ⚠️ демо" if r["demo"] else ""
        lines.append(
            f"| {r['date']} | [{r['topic']}]({r['dir']}/) | {r['owner']} | {r['role']} | "
            f"{r['candidates']} | {r['selected']} | {r['pages']}"
            + (f" (ошибок {r['failed']})" if r["failed"] else "")
            + f" | {r['used']}/{r['limit']} | {r['source']}{demo} |"
        )
    if not rows:
        lines.append("| — | Пока нет ни одной темы | | | | | | | |")

    path = out_dir / INDEX_FILE
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
