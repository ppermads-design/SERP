"""CLI пайплайна подбора конкурентов.

Команды:
  run      — полный цикл: сбор выдачи → фильтр → агрегация → интерактивный HTML
  export   — выгрузка выбранного набора в MD/HTML/JSON (по списку доменов)
  doctor   — проверка окружения (ключи источников, конфиг, запросы)
  fetch-pages — скачать полные страницы конкурентов из selection в .html и .md

Примеры:
  python3 -m serp_pipeline run --source demo
  python3 -m serp_pipeline run --source auto            # Яндекс, при капче → Google
  python3 -m serp_pipeline run --source google_direct   # только Google, без ключей
  python3 -m serp_pipeline run --source xmlriver --engine google
  python3 -m serp_pipeline run --source demo --select domain1.ru,domain2.ru
  python3 -m serp_pipeline export --data out/competitors.json \
      --select-file selection.txt --out out
  python3 -m serp_pipeline doctor
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import aggregate, blocklist, journal, page_structure, render
from .config import PipelineConfig, load_config
from .sources import SOURCES, fetch as fetch_source


def _load_selection_arg(args) -> list[str]:
    domains: list[str] = []
    if getattr(args, "select", None):
        domains += [d.strip().lower().removeprefix("www.")
                    for d in args.select.split(",") if d.strip()]
    if getattr(args, "select_file", None):
        p = Path(args.select_file)
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip().lower().removeprefix("www.")
                if line and not line.startswith("#"):
                    domains.append(line)
    # сохраняем порядок, убираем дубли
    return list(dict.fromkeys(domains))


def _emit_selection(cfg: PipelineConfig, ranked: list[Candidate_alias], meta: dict,
                    selected_domains: list[str], out_dir: Path) -> None:
    from .aggregate import Candidate  # noqa: F811 — тип для аннотации
    by_domain = {c.domain: c for c in ranked}
    unknown = [d for d in selected_domains if d not in by_domain]
    selected = [by_domain[d] for d in selected_domains if d in by_domain]
    if unknown:
        print(f"⚠️  Домены не найдены среди кандидатов: {', '.join(unknown)}")
    if not selected:
        print("⚠️  Пустой набор для экспорта.")
        return
    rows = render._selection_rows(selected)
    out_dir.mkdir(parents=True, exist_ok=True)
    md = render.export_markdown(rows, meta)
    html = render.export_html(rows, meta)
    js = render.export_json(rows, meta)
    (out_dir / "selection.md").write_text(md, encoding="utf-8")
    (out_dir / "selection.html").write_text(html, encoding="utf-8")
    (out_dir / "selection.json").write_text(js, encoding="utf-8")
    print(f"✅ Экспорт выбранного ({len(selected)}): "
          f"{out_dir/'selection.md'}, {out_dir/'selection.html'}, {out_dir/'selection.json'}")


# alias, чтобы аннотация выше не падала до импорта
Candidate_alias = aggregate.Candidate


def cmd_run(args) -> int:
    cfg = load_config(args.config, args.queries)
    if args.depth:
        cfg.depth = args.depth
    if getattr(args, "max_requests", None) is not None:
        cfg.xmlriver["max_requests"] = args.max_requests
    if args.page_fetch:
        cfg.page_fetch = dict(cfg.page_fetch, enabled=True)

    if not cfg.queries:
        print("❌ Нет запросов: заполните config/queries.txt (или укажите --queries).")
        return 2
    if not cfg.regions:
        print("❌ Нет регионов: заполните config/pipeline.json (regions).")
        return 2

    started = time.time()
    source = args.source
    print(f"▶ Источник: {source} · ПС: {cfg.engine} · "
          f"регионы: {', '.join(r.name for r in cfg.regions)} · "
          f"запросов: {len(cfg.queries)} · глубина: {cfg.depth}")

    items, report = fetch_source(source, cfg, engine=args.engine)
    print(f"  собрано позиций: {len(items)}; запросов получено: {report.fetched}; "
          f"не получено: {len(report.fetch_failed)}")
    for n in report.notes:
        print(f"  ℹ️ {n}")

    split = blocklist.split_results([it.to_dict() for it in items], cfg.blocklist)
    print(f"  после фильтра посредников: {len(split.kept)} позиций "
          f"(исключено {len(split.excluded)})")

    fixture_pages = {}
    if source == "demo":
        from .sources.demo import load_pages_fixture
        fixture_pages = load_pages_fixture()

    # страницы анализируем только по не-посредникам
    kept_items = [it for it in items
                  if blocklist.classify(it.url, cfg.blocklist) is None]
    pages_info = page_structure.build_pages_info(items=kept_items, cfg=cfg,
                                                 fixture=fixture_pages)

    ranked = aggregate.aggregate(kept_items, cfg, pages_info)
    warnings = aggregate.check_min_competitors(ranked, cfg)

    meta = render.build_meta(cfg, report, warnings,
                             blocklist.excluded_summary(split.excluded),
                             raw_count=len(items), excluded_count=len(split.excluded))
    meta["counts"]["candidates"] = len(ranked)
    from .sources import engines_summary
    meta["engines"] = engines_summary(items)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # сырые данные + журнал исключений
    (out_dir / "serp_raw.json").write_text(
        json.dumps([it.to_dict() for it in items], ensure_ascii=False, indent=1),
        encoding="utf-8")
    (out_dir / "excluded.json").write_text(
        json.dumps([e.__dict__ for e in split.excluded], ensure_ascii=False, indent=1),
        encoding="utf-8")
    cand_dicts = [_cand_dict(c) for c in ranked]
    (out_dir / "competitors.json").write_text(
        json.dumps({"meta": meta, "candidates": cand_dicts}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    excluded_sample = [
        {"url": e.url, "domain": e.domain, "label": e.label,
         "query": e.query, "region": e.region, "position": e.position}
        for e in split.excluded[:200]
    ]
    interactive = out_dir / render.INTERACTIVE_NAME
    # убираем устаревшее имя, если файл создавался прежней версией
    legacy = out_dir / "competitors.html"
    if legacy.exists() and legacy != interactive:
        legacy.unlink()
    render.write_interactive(interactive, cand_dicts, meta, excluded_sample)

    # паспорт прогона: кто, когда, сколько потратил (run.json + общий каталог тем)
    owner = getattr(args, "owner", None) or os.environ.get("SERP_OWNER") or "—"
    topic = getattr(args, "topic", None) or out_dir.name
    journal.update_run(out_dir, **journal.run_payload(
        owner=owner,
        role=os.environ.get("SERP_ROLE", "—"),
        topic=topic,
        started=started,
        source=report.source,
        engines=meta.get("engines") or {},
        queries=cfg.queries,
        regions=[{"id": r.id, "name": r.name, "lr": r.lr} for r in cfg.regions],
        budget_used=report.budget_used,
        budget_limit=report.budget_limit or int(cfg.xmlriver.get("max_requests", 50) or 0),
        counts={"raw": len(items), "excluded": len(split.excluded), "candidates": len(ranked)},
        is_demo=(source == "demo"),
        notes=list(report.notes),
    ))
    journal.build_index(out_dir)

    print(f"✅ Интерактивный файл: {interactive}")
    print(f"   данные: {out_dir / 'competitors.json'} · "
          f"сырая выдача: {out_dir / 'serp_raw.json'} · "
          f"исключённые: {out_dir / 'excluded.json'}")
    if warnings:
        for w in warnings:
            print(f"   ⚠️ {w}")
    print(f"   кандидатов: {len(ranked)} (минимум {cfg.min_competitors}); "
          f"порог выбора: {cfg.selection.min}–{cfg.selection.max}")
    if meta.get("engines"):
        print(f"   движки: {', '.join(f'{k}={v}' for k, v in meta['engines'].items())}")

    sel = _load_selection_arg(args)
    if sel:
        _emit_selection(cfg, ranked, meta, sel, out_dir)
    else:
        print(f"   → Откройте «{render.INTERACTIVE_NAME}», отметьте 10–15 конкурентов "
              "и нажмите «Экспорт Markdown» / «Экспорт HTML».")
    return 0


def _cand_dict(c: aggregate.Candidate) -> dict:
    return {
        "domain": c.domain, "title": c.title, "score": c.score,
        "structure": c.structure, "structure_note": c.structure_note,
        "regions": c.regions, "regions_count": c.regions_count,
        "queries": c.queries, "query_urls": c.query_urls, "best_url": c.best_url,
        "queries_count": c.queries_count,
        "best_pos": c.best_pos, "avg_pos": c.avg_pos, "top3_count": c.top3_count,
        "sample_urls": c.sample_urls,
    }


def cmd_export(args) -> int:
    data_path = Path(args.data)
    if not data_path.exists():
        print(f"❌ Нет файла данных: {data_path} (сначала выполните run).")
        return 2
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    meta = payload["meta"]
    cands = payload["candidates"]
    domains = _load_selection_arg(args)
    if not domains:
        print("❌ Укажите --select domain1,domain2 или --select-file file.txt")
        return 2
    by_domain = {c["domain"]: c for c in cands}
    unknown = [d for d in domains if d not in by_domain]
    selected = [by_domain[d] for d in domains if d in by_domain]
    if unknown:
        print(f"⚠️  Не среди кандидатов: {', '.join(unknown)}")
    if not selected:
        print("❌ Ни один домен не найден среди кандидатов.")
        return 2
    sel_min, sel_max = meta.get("selection", {}).get("min", 10), meta.get("selection", {}).get("max", 15)
    if not (sel_min <= len(selected) <= sel_max):
        print(f"⚠️  Выбрано {len(selected)}, порог {sel_min}–{sel_max} — экспорт всё равно выполняется.")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    from .aggregate import STRUCTURE_LABEL
    rows = []
    for i, c in enumerate(selected, 1):
        row = dict(c)
        row["n"] = i
        row["structure_label"] = STRUCTURE_LABEL.get(
            row.get("structure", "unknown"), row.get("structure", ""))
        rows.append(row)
    (out_dir / "selection.md").write_text(render.export_markdown(rows, meta), encoding="utf-8")
    (out_dir / "selection.html").write_text(render.export_html(rows, meta), encoding="utf-8")
    (out_dir / "selection.json").write_text(render.export_json(rows, meta), encoding="utf-8")
    print(f"✅ Экспорт ({len(selected)}): {out_dir/'selection.md'}, "
          f"{out_dir/'selection.html'}, {out_dir/'selection.json'}")
    journal.update_run(out_dir, selection={
        "count": len(selected),
        "domains": [c["domain"] for c in selected],
        "files": ["selection.md", "selection.html", "selection.json"],
    })
    journal.build_index(out_dir)
    return 0


def cmd_index(args) -> int:
    """Пересобрать каталог тем out/index.md по паспортам run.json."""
    out_dir = Path(args.out)
    if not out_dir.exists():
        print(f"❌ Нет каталога {out_dir}")
        return 2
    path = journal.build_index(out_dir)
    topics = len(list(out_dir.glob(f"*/{journal.RUN_FILE}")))
    print(f"✅ Каталог тем: {path} · тем: {topics}")
    return 0


def cmd_doctor(args) -> int:
    cfg = load_config(args.config, args.queries)
    print("serp-pipeline doctor")
    print(f"  конфиг:        {'ok' if cfg.regions else 'ПУСТ'} · регионов: {len(cfg.regions)} "
          f"({', '.join(f'{r.name} lr={r.lr}' for r in cfg.regions)})")
    print(f"  запросы:       {len(cfg.queries)} шт. {'ok' if cfg.queries else 'ПУСТ — заполните config/queries.txt'}")
    print(f"  фильтр:        категорий в blocklist: {len(cfg.blocklist.get('categories', {}))}")
    env = {
        "XMLRIVER_USER": bool(os.environ.get("XMLRIVER_USER")),
        "XMLRIVER_KEY": bool(os.environ.get("XMLRIVER_KEY")),
        "YANDEX_API_KEY": bool(os.environ.get("YANDEX_API_KEY")),
        "YANDEX_FOLDER_ID": bool(os.environ.get("YANDEX_FOLDER_ID")),
    }
    for k, v in env.items():
        print(f"  {k:<16} {'задан' if v else 'не задан'}")
    print(f"  лимит XMLRiver:   {cfg.xmlriver.get('max_requests', 50)} обращений на прогон "
          f"(переопределяется --max-requests; 0 = без лимита)")
    print(f"  глубина выдачи:   {cfg.depth}")
    print(f"  доступные источники: {', '.join(SOURCES)}")
    print("  демо-сбор:     python3 -m serp_pipeline run --source demo")
    return 0


def cmd_fetch_pages(args) -> int:
    """Скачивание полных страниц конкурентов из готового selection."""
    from . import pages  # отдельный шаг, сбор выдачи не затрагивает
    return pages.run(args)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="serp_pipeline",
                                 description="Подбор SEO-конкурентов из выдачи + интерактивный выбор")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="полный цикл сбора и сборки интерактивного HTML")
    p_run.add_argument("--source", choices=SOURCES, default="demo",
                       help="источник выдачи: demo | auto (Яндекс→Google-фолбэк) | "
                            "direct | google_direct | xmlriver | yandex_cloud")
    p_run.add_argument("--engine", choices=("yandex", "google"), default="yandex",
                       help="движок для --source xmlriver (по умолчанию yandex)")
    p_run.add_argument("--config", default=None, help="путь к pipeline.json")
    p_run.add_argument("--queries", default=None, help="путь к списку запросов")
    p_run.add_argument("--out", default="out", help="каталог выходных файлов")
    p_run.add_argument("--depth", type=int, default=None, help="глубина выдачи (переопределяет конфиг)")
    p_run.add_argument("--max-requests", type=int, default=None,
                       help="лимит обращений XMLRiver на прогон "
                            "(переопределяет xmlriver.max_requests; 0 = без лимита)")
    p_run.add_argument("--page-fetch", action="store_true", help="живо запросить главные страницы конкурентов")
    p_run.add_argument("--select", default=None, help="список доменов через запятую — сразу экспортировать")
    p_run.add_argument("--select-file", default=None, help="файл со списком доменов (по одному в строке)")
    p_run.add_argument("--owner", default=None, help="кто работает (имя) — пишется в run.json")
    p_run.add_argument("--topic", default=None, help="тема страницы — пишется в run.json")
    p_run.set_defaults(func=cmd_run)

    p_exp = sub.add_parser("export", help="экспорт выбранного набора в MD/HTML/JSON")
    p_exp.add_argument("--data", required=True, help="путь к competitors.json")
    p_exp.add_argument("--select", default=None, help="домены через запятую")
    p_exp.add_argument("--select-file", default=None, help="файл со списком доменов")
    p_exp.add_argument("--out", default="out", help="каталог выходных файлов")
    p_exp.set_defaults(func=cmd_export)

    p_doc = sub.add_parser("doctor", help="проверка конфигурации и ключей")
    p_doc.add_argument("--config", default=None)
    p_doc.add_argument("--queries", default=None)
    p_doc.set_defaults(func=cmd_doctor)

    p_idx = sub.add_parser("index", help="пересобрать каталог тем out/index.md")
    p_idx.add_argument("--out", default="out", help="каталог тем")
    p_idx.set_defaults(func=cmd_index)

    p_pages = sub.add_parser(
        "fetch-pages",
        help="скачать полные страницы конкурентов из selection в .html и .md")
    p_pages.add_argument("--selection", default="out/selection.json",
                         help="результат export (по умолчанию out/selection.json)")
    p_pages.add_argument("--out", default="out", help="каталог результатов")
    p_pages.add_argument("--pages-dir", default=None,
                         help="куда класть страницы (по умолчанию <out>/pages)")
    p_pages.add_argument("--config", default=None, help="путь к pipeline.json")
    p_pages.add_argument("--only", default=None,
                         help="скачать только эти домены (через запятую)")
    p_pages.add_argument("--list", default=None,
                         help="список из HTML выбора («1. domain.by/path», «1.2 domain.by/blog/x»); "
                              "файл или - для stdin")
    p_pages.add_argument("--timeout", type=float, default=20.0, help="таймаут запроса, сек")
    p_pages.add_argument("--delay", type=float, default=1.0, help="пауза между доменами, сек")
    p_pages.add_argument("--retries", type=int, default=2, help="попыток на домен")
    p_pages.add_argument("--max-bytes", type=int, default=5_000_000,
                         help="потолок размера страницы, байт")
    p_pages.add_argument("--ignore-robots", action="store_true",
                         help="не проверять robots.txt (по умолчанию соблюдается)")
    p_pages.add_argument("--strict-tls", action="store_true",
                         help="не отключать проверку TLS-сертификата на битых сайтах")
    p_pages.set_defaults(func=cmd_fetch_pages)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
