"""Смоук-тест пайплайна: офлайн-прогон всего конвейера на демо-данных.

Запуск:  python3 tests/test_smoke.py   (или python3 -m pytest tests/ -q)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from serp_pipeline import blocklist, render  # noqa: E402
from serp_pipeline.__main__ import main as cli_main  # noqa: E402
from serp_pipeline.aggregate import STRUCTURE_LABEL  # noqa: E402
from serp_pipeline.config import load_config  # noqa: E402
from serp_pipeline.sources import SourceReport, engines_summary, merge_fallback  # noqa: E402
from serp_pipeline.sources.base import SerpItem  # noqa: E402
from serp_pipeline.sources.google_direct import parse_google  # noqa: E402

# config/queries.txt — пустой шаблон: тесты не зависят от того, какая тема
# сейчас вписана в конфиг, и приносят свой список запросов.
DEMO_QUERIES = [
    "волосковый перманент бровей",
    "перманент бровей волосковая техника",
    "сделать перманент бровей в волосковой технике",
    "сколько стоит перманент бровей в волосковой технике",
]


def queries_file() -> Path:
    """Временный список запросов для прогона."""
    path = Path(tempfile.mkdtemp()) / "queries.txt"
    path.write_text("\n".join(DEMO_QUERIES) + "\n", encoding="utf-8")
    return path


def test_google_parser():
    """Парсер Google: органика, /url?q= редиректы, отсев внутренних ссылок."""
    html = """
    <div><a href="https://studio-prime.ru/landing"><h3>Студия Прайм — дизайн</h3></a></div>
    <div><a href="/url?q=https://atelier-1.ru/uslugi&sa=U"><h3>Ателье-1</h3></a></div>
    <div><a href="https://www.google.com/search?q=x"><h3>Внутренняя Google</h3></a></div>
    <div><a href="https://studio-prime.ru/dup"><h3>Дубль домена</h3></a></div>
    """
    items = parse_google(html, "дизайн студия", "moscow", 10)
    assert len(items) == 2, f"ожидалось 2 результата, получено {len(items)}"
    assert items[0].domain == "studio-prime.ru"
    assert items[1].url == "https://atelier-1.ru/uslugi", "редирект /url?q= не развёрнут"
    assert all(i.engine == "google" for i in items)


def test_xmlriver_budget():
    """Лимит обращений XMLRiver: счётчик, обрыв на лимите, честные budget_limit."""
    from serp_pipeline.sources import xmlriver

    saved = {k: os.environ.get(k) for k in ("XMLRIVER_USER", "XMLRIVER_KEY")}
    os.environ["XMLRIVER_USER"] = "test_user"
    os.environ["XMLRIVER_KEY"] = "test_key"
    try:
        cfg = load_config(None, queries_file())
        cfg.xmlriver["max_requests"] = 3

        calls = {"n": 0}

        def fake_fetch_page(endpoint, params, retries, budget=None):
            xmlriver._take(budget)          # тот же учёт, что в настоящем _fetch_page
            calls["n"] += 1
            return [(f"https://site{calls['n']}.ru/", "T")]

        orig = xmlriver._fetch_page
        xmlriver._fetch_page = fake_fetch_page
        try:
            items, rep = xmlriver.fetch(cfg, engine="yandex")
        finally:
            xmlriver._fetch_page = orig

        pairs_total = len(cfg.regions) * len(cfg.queries)   # 4 × 8 = 32
        assert calls["n"] == 3, f"обращений {calls['n']} != 3 (лимит)"
        # фейковая страница отдаёт по 1 URL → по 1 позиции на собранную пару
        assert len(items) == 3, f"собрано {len(items)} позиций, ожидалось 3"
        budget_fails = [f for f in rep.fetch_failed
                        if str(f.get("reason", "")).startswith("budget_limit")]
        assert len(budget_fails) == pairs_total - 3, \
            f"budget_limit помечено {len(budget_fails)}, ожидалось {pairs_total - 3}"
        assert any("Бюджет XMLRiver: 3/3" in n for n in rep.notes), \
            "в отчёте нет строки о бюджете"
        # недобранное — это «лимит», а не «пустая выдача»
        assert all(f["reason"] == "budget_limit_3" for f in budget_fails)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_merge_fallback():
    """Фолбэк: пара, закрытая Google, выбывает из fetch_failed."""
    y_items = [SerpItem(query="q1", region="moscow", position=1,
                        url="https://a.ru/", domain="a.ru", engine="yandex")]
    y_rep = SourceReport(source="yandex_direct", fetched=1,
                         fetch_failed=[{"query": "q2", "region": "moscow", "reason": "captcha"}])
    g_items = [SerpItem(query="q2", region="moscow", position=1,
                        url="https://b.ru/x", domain="b.ru", engine="google")]
    g_rep = SourceReport(source="google_direct", fetched=1)
    items, rep = merge_fallback(y_items, y_rep, g_items, g_rep,
                                "yandex_direct", "google_direct")
    assert len(items) == 2
    assert rep.fetch_failed == [], "закрытая пара должна выбыть из failed"
    assert engines_summary(items) == {"yandex": 1, "google": 1}
    assert any("Фолбэк" in n for n in rep.notes)


def test_blocklist_filters_middlemen():
    cfg = load_config()
    cases = {
        "https://avito.ru/uslugi": "intermediary",
        "https://yandex.ru/maps/?text=x": "maps",
        "https://2gis.by/search/x": "maps",
        "https://market.yandex.ru/search": "marketplace",
        "https://biglion.ru/city": "discount",
        "https://dzen.ru/article": "media",
        "https://vk.com/wall": "social",
        "https://styleme.ru/dizajn": None,           # настоящая организация
        "https://brestdesign.by/uslugi": None,
    }
    for url, expected in cases.items():
        verdict = blocklist.classify(url, cfg.blocklist)
        cat = verdict[0] if verdict else None
        assert cat == expected, f"{url}: ожидалось {expected}, получено {cat}"


def test_full_demo_run(tmp_path: Path):
    out = tmp_path / "out"
    rc = cli_main(["run", "--source", "demo", "--out", str(out), "--queries", str(queries_file())])
    assert rc == 0

    # 1. есть интерактивный html с валидным встроенным JSON
    html_path = out / render.INTERACTIVE_NAME
    assert html_path.exists(), f"нет файла {render.INTERACTIVE_NAME}"
    assert not (out / "competitors.html").exists(), "устаревшее имя файла осталось"
    html = html_path.read_text(encoding="utf-8")
    m = re.search(r"const DATA = (\{.*?\});\n", html, re.S)
    assert m, "в html нет блока DATA"
    data = json.loads(m.group(1).replace("<\\/", "</"))
    meta, cands = data["meta"], data["candidates"]

    # 2. минимум 25 кандидатов — требование заказчика
    assert len(cands) >= 25, f"кандидатов {len(cands)} < 25"
    assert meta["counts"]["candidates"] == len(cands)

    # 3. посредники исключены: ни один кандидат не из blocklist
    cfg = load_config()
    for c in cands:
        url = f"https://{c['domain']}/"
        assert blocklist.classify(url, cfg.blocklist) is None, \
            f"посредник просочился в кандидаты: {c['domain']}"

    # 4. все 4 региона присутствуют в кандидатах
    regions_in_data = {r["id"] for r in meta["regions"]}
    assert regions_in_data == {"brest", "minsk", "moscow", "spb"}
    used = set()
    for c in cands:
        used.update(c["regions"].keys())
    assert used == regions_in_data, f"регионы без кандидатов: {regions_in_data - used}"

    # 5. структура публикации классифицирована, «отдельные страницы» предпочитаются
    for c in cands:
        assert c["structure"] in STRUCTURE_LABEL, c["structure"]
    assert any(c["structure"] == "separate" for c in cands), "нет сайтов с отдельными страницами"

    # 6. порог выбора 10–15 прокинут в интерфейс
    assert meta["selection"] == {"min": 10, "max": 15}

    # 7. демо помечен
    assert meta["is_demo"] is True
    assert "ДЕМО" in html

    # 7а. конечные ссылки на страницы конкурентов — в данных и в интерфейсе
    #     (depth 10 × 8 запросов × 4 региона = 320 позиций)
    assert meta.get("engines") == {"demo": 320}, meta.get("engines")
    for c in cands[:5]:
        assert c.get("best_url", "").startswith("http"), f"нет best_url у {c['domain']}"
        assert c.get("query_urls"), f"нет query_urls у {c['domain']}"
    assert "Страница в топе" in html, "нет колонки «Страница в топе»"
    assert cands[0]["best_url"] in html, "конечная ссылка не встроена в html"
    # запросы кликабельны (ссылка на конкретную страницу)
    some_query_url = next(iter(cands[0]["query_urls"].values()))
    assert some_query_url in html, "ссылки запрос→страница не встроены в html"

    # 8. журнал исключений непуст и содержит посредников
    excluded = json.loads((out / "excluded.json").read_text(encoding="utf-8"))
    assert len(excluded) > 0
    assert any("avito" in e["domain"] or "2gis" in e["domain"] or "yandex" in e["domain"]
               for e in excluded), "среди исключённых нет ожидаемых посредников"

    # 9. экспорт выбранного набора (12 доменов — в диапазоне 10–15)
    top12 = ",".join(c["domain"] for c in cands[:12])
    rc = cli_main(["run", "--source", "demo", "--out", str(out),
                   "--queries", str(queries_file()), "--select", top12])
    assert rc == 0
    md = (out / "selection.md").read_text(encoding="utf-8")
    sel_html = (out / "selection.html").read_text(encoding="utf-8")
    assert md.startswith("# Конкуренты")
    assert md.count("### ") == 12, "в md не 12 карточек"
    assert "Брест" in md and "Минск" in md and "Москва" in md and "Санкт-Петербург" in md, \
        "в md нет названий всех регионов"
    assert "<!DOCTYPE html>" in sel_html and "Сводная таблица" in sel_html
    # посредники не попали в экспорт
    for bad in ("avito", "2gis", "yell", "biglion", "dzen"):
        assert bad not in md, f"посредник {bad} в экспорте"

    # 10. экспорт через отдельную команду export
    sel_file = out / "sel.txt"
    sel_file.write_text("\n".join(c["domain"] for c in cands[12:22]), encoding="utf-8")
    rc = cli_main(["export", "--data", str(out / "competitors.json"),
                   "--select-file", str(sel_file), "--out", str(out / "exp")])
    assert rc == 0
    assert (out / "exp" / "selection.md").exists()
    assert (out / "exp" / "selection.html").exists()


def test_selection_rows_and_exports_pure():
    """Чистые функции экспорта без CLI."""
    from serp_pipeline.aggregate import Candidate
    cfg = load_config()
    c = Candidate(domain="example-studio.ru", title="Пример Студии",
                  regions={"moscow": [1, 2], "spb": [5]}, queries={"запрос": 1},
                  sample_urls=["https://example-studio.ru/landing"],
                  structure="separate", structure_note="тест")
    c.finalize(cfg.depth)
    meta = render.build_meta(cfg, type("R", (), {
        "source": "demo", "fetch_failed": [], "notes": [], "fetched": 0, "ok": True
    })(), [], [], raw_count=1, excluded_count=0)
    meta["counts"]["candidates"] = 1
    rows = render._selection_rows([c])
    md = render.export_markdown(rows, meta)
    html = render.export_html(rows, meta)
    assert "example-studio.ru" in md and "Отдельные страницы" in md
    assert "Москва" in md, "нет имени региона в md"
    assert "example-studio.ru" in html


if __name__ == "__main__":
    test_blocklist_filters_middlemen()
    print("✅ test_blocklist_filters_middlemen")
    test_google_parser()
    print("✅ test_google_parser")
    test_xmlriver_budget()
    print("✅ test_xmlriver_budget")
    test_merge_fallback()
    print("✅ test_merge_fallback")
    with tempfile.TemporaryDirectory() as td:
        test_full_demo_run(Path(td))
    print("✅ test_full_demo_run")
    test_selection_rows_and_exports_pure()
    print("✅ test_selection_rows_and_exports_pure")
    print("Все тесты прошли.")
