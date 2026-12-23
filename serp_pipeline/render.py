"""Сборка интерактивного HTML и экспортных файлов (MD / HTML / JSON).

Интерактивный файл «Подбор конкурентов · интерактивный выбор.html» —
самодостаточный документ с встроенными данными: открывается двойным
кликом, работает офлайн. В нём фильтры, колонка «Страница в топе» с
конечными ссылками для ручной проверки, выбор 10–15 конкурентов (пороги
из конфига) и кнопки экспорта выбранного в Markdown и HTML — готовых
для GitHub.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .aggregate import STRUCTURE_LABEL, Candidate
from .config import PipelineConfig

# Имя интерактивного файла — как его называет заказчик
INTERACTIVE_NAME = "Подбор конкурентов · интерактивный выбор.html"


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")


def _path_short(url: str) -> str:
    """Короткое отображение URL: путь (+домен, если хоста нет)."""
    from urllib.parse import urlparse
    try:
        p = urlparse(url)
    except ValueError:
        return url
    path = (p.path or "/").rstrip("/") or "/"
    return path if path != "/" else (p.netloc or "/")


def build_meta(cfg: PipelineConfig, source_report, warnings: list[str],
               excluded_summary: list[dict], raw_count: int, excluded_count: int) -> dict:
    return {
        "generated_at": _now_iso(),
        "source": source_report.source,
        "engine": cfg.engine,
        "is_demo": source_report.source == "demo",
        "depth": cfg.depth,
        "min_competitors": cfg.min_competitors,
        "selection": {"min": cfg.selection.min, "max": cfg.selection.max},
        "regions": [{"id": r.id, "name": r.name, "lr": r.lr} for r in cfg.regions],
        "queries": cfg.queries,
        "counts": {
            "raw_results": raw_count,
            "excluded_urls": excluded_count,
            "excluded_summary_items": len(excluded_summary),
            "candidates": None,  # заполняется при сборке
        },
        "fetch": {
            "failed": source_report.fetch_failed,
            "notes": source_report.notes,
        },
        "warnings": warnings,
        "excluded_summary": excluded_summary,
    }


# ---------------------------------------------------------------------------
# Экспорт выбранного набора (используется и в Python CLI, и в JS страницы)
# ---------------------------------------------------------------------------

def _selection_rows(selected: list[Candidate]) -> list[dict]:
    rows = []
    for i, c in enumerate(selected, 1):
        rows.append({
            "n": i,
            "domain": c.domain,
            "title": c.title,
            "score": c.score,
            "structure": c.structure,
            "structure_label": STRUCTURE_LABEL.get(c.structure, c.structure),
            "structure_note": c.structure_note,
            "regions": c.regions,
            "regions_count": c.regions_count,
            "queries": c.queries,
            "query_urls": getattr(c, "query_urls", {}),
            "best_url": getattr(c, "best_url", ""),
            "queries_count": c.queries_count,
            "best_pos": c.best_pos,
            "avg_pos": c.avg_pos,
            "top3_count": c.top3_count,
            "sample_urls": c.sample_urls,
        })
    return rows


def export_markdown(selected: list[dict], meta: dict) -> str:
    """selected — список dict из _selection_rows()."""
    L: list[str] = []
    demo_note = " ⚠️ **ДЕМО-ДАННЫЕ** (синтетические, не живая выдача)." if meta.get("is_demo") else ""
    L.append(f"# Конкуренты — выгрузка от {meta['generated_at']}{demo_note}")
    L.append("")
    L.append(f"- **Источник:** `{meta['source']}` · **ПС:** {meta['engine']} · **Глубина выдачи:** {meta['depth']}")
    regions = ", ".join(f"{r['name']} (lr={r['lr']})" for r in meta["regions"])
    L.append(f"- **Регионы:** {regions}")
    L.append(f"- **Запросы ({len(meta['queries'])}):** " + "; ".join(meta["queries"]))
    L.append(f"- **Кандидатов после фильтрации:** {meta['counts'].get('candidates')} · "
             f"исключено URL-позиций посредников: {meta['counts'].get('excluded_urls')}")
    L.append(f"- **Выбрано конкурентов:** {len(selected)}")
    if meta.get("warnings"):
        for w in meta["warnings"]:
            L.append(f"- ⚠️ {w}")
    L.append("")
    region_names = {rg["id"]: rg["name"] for rg in meta.get("regions", [])}
    L.append("## Сводная таблица")
    L.append("")
    L.append("| # | Домен | Название | Регионы | Запросов | Ср. поз. | Лучшая | Структура страниц | Score |")
    L.append("|---|-------|----------|---------|----------|----------|--------|--------------------|-------|")
    for r in selected:
        regs = ", ".join(region_names.get(rid, rid) for rid in r["regions"])
        title = (r["title"] or "—").replace("|", "\\|")[:60]
        link = r.get("best_url") or f"https://{r['domain']}"
        L.append(f"| {r['n']} | [{r['domain']}]({link}) | {title} | {regs} "
                 f"| {r['queries_count']} | {r['avg_pos']} | {r['best_pos']} "
                 f"| {r['structure_label']} | {r['score']} |")
    L.append("")
    L.append("## Карточки конкурентов")
    L.append("")
    for r in selected:
        L.append(f"### {r['n']}. {r['domain']}" + (f" — {r['title']}" if r["title"] else ""))
        L.append("")
        best = r.get("best_url") or f"https://{r['domain']}"
        L.append(f"- **Страница для проверки:** [{best}]({best})")
        L.append(f"- **Тип:** https://{r['domain']}")
        regs = ", ".join(f"{region_names.get(rid, rid)} (поз. {', '.join(map(str, sorted(set(r['regions'][rid]))))})"
                         for rid in r["regions"])
        L.append(f"- **Регионы в выдаче:** {regs}")
        L.append(f"- **Покрытие запросов:** {r['queries_count']}, ср. позиция {r['avg_pos']}, лучшая {r['best_pos']}, топ-3: {r['top3_count']}")
        L.append(f"- **Структура публикации:** {r['structure_label']}")
        if r["structure_note"]:
            L.append(f"  - {r['structure_note']}")
        if r["sample_urls"]:
            L.append("- **Примеры страниц в выдаче:**")
            for u in r["sample_urls"]:
                L.append(f"  - {u}")
        L.append("- **Позиции по запросам (кликабельно):**")
        q_urls = r.get("query_urls") or {}
        for q, p in sorted(r["queries"].items(), key=lambda kv: kv[1]):
            u = q_urls.get(q)
            L.append(f"  - {p}. [{q}]({u})" if u else f"  - {p}. {q}")
        L.append("")
    return "\n".join(L)


def export_html(selected: list[dict], meta: dict) -> str:
    """Самодостаточный HTML-отчёт выбранного набора (для GitHub/архива)."""
    demo_banner = ""
    if meta.get("is_demo"):
        demo_banner = ('<div class="banner warn">⚠️ ДЕМО-ДАННЫЕ: синтетическая выдача, '
                       'не является результатом живого сбора.</div>')
    regions = ", ".join(f"{r['name']} (lr={r['lr']})" for r in meta["regions"])
    rows_html = []
    for r in selected:
        best = r.get("best_url") or f"https://{r['domain']}"
        rows_html.append(f"""<tr>
<td>{r['n']}</td>
<td><a href="{best}" target="_blank" rel="noopener">{r['domain']}</a></td>
<td>{_esc(r['title'])}</td>
<td>{r['regions_count']}</td><td>{r['queries_count']}</td>
<td>{r['avg_pos']}</td><td>{r['best_pos']}</td>
<td>{r['structure_label']}</td><td>{r['score']}</td></tr>""")
    cards = []
    for r in selected:
        best = r.get("best_url") or f"https://{r['domain']}"
        q_urls = r.get("query_urls") or {}
        qs = "".join(
            (f"<li><b>{p}.</b> <a href=\"{_esc(q_urls[q])}\" target=\"_blank\" rel=\"noopener\">{_esc(q)}</a></li>"
             if q_urls.get(q) else f"<li><b>{p}.</b> {_esc(q)}</li>")
            for q, p in sorted(r["queries"].items(), key=lambda kv: kv[1]))
        urls = "".join(f'<li><a href="{u}" target="_blank" rel="noopener">{_esc(u)}</a></li>' for u in r["sample_urls"])
        regs = ", ".join(f"{rid}: поз. {', '.join(map(str, sorted(set(r['regions'][rid]))))}" for rid in r["regions"])
        cards.append(f"""<section class="card">
<h3>{r['n']}. <a href="{best}" target="_blank" rel="noopener">{r['domain']}</a></h3>
<p class="muted">{_esc(r['title'])}</p>
<ul>
<li><b>Страница для проверки:</b> <a href="{best}" target="_blank" rel="noopener" class="mono">{_esc(best)}</a></li>
<li><b>Регионы:</b> {_esc(regs)}</li>
<li><b>Покрытие:</b> {r['queries_count']} запросов · ср. {r['avg_pos']} · лучшая {r['best_pos']} · топ-3: {r['top3_count']} · score {r['score']}</li>
<li><b>Структура:</b> {r['structure_label']}{(' — ' + _esc(r['structure_note'])) if r['structure_note'] else ''}</li>
</ul>
{('<p class="muted">Примеры страниц:</p><ul class="urls">' + urls + '</ul>') if urls else ''}
<details><summary>Позиции по запросам (кликабельно)</summary><ol>{qs}</ol></details>
</section>""")
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Конкуренты — выгрузка {meta['generated_at'][:10]}</title>
<style>
body{{font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1b1f24}}
.wrap{{max-width:1080px;margin:0 auto;padding:24px}}
h1{{font-size:24px}} .banner{{padding:10px 14px;border-radius:8px;margin:12px 0;font-size:14px}}
.banner.warn{{background:#fff3cd;border:1px solid #ffe08a}}
.meta{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:14px 18px;font-size:14px;line-height:1.6}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e3e6ea;border-radius:10px;overflow:hidden;font-size:14px}}
th,td{{padding:8px 10px;border-bottom:1px solid #eef1f4;text-align:left}}
th{{background:#f0f2f5;position:sticky;top:0}}
.card{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:16px 20px;margin:14px 0}}
.card h3{{margin:0 0 4px}} .muted{{color:#667}} .urls{{font-size:13px;word-break:break-all}}
a{{color:#0b57d0}}
@media print{{.banner{{display:none}} body{{background:#fff}}}}
</style></head><body><div class="wrap">
<h1>Конкуренты — выгрузка от {meta['generated_at']}</h1>
{demo_banner}
<div class="meta">
<b>Источник:</b> {meta['source']} · <b>ПС:</b> {meta['engine']} · <b>Глубина:</b> {meta['depth']}<br>
<b>Регионы:</b> { _esc(regions) }<br>
<b>Запросы ({len(meta['queries'])}):</b> {_esc('; '.join(meta['queries']))}<br>
<b>Кандидатов:</b> {meta['counts'].get('candidates')} · <b>Исключено URL-позиций посредников:</b> {meta['counts'].get('excluded_urls')} · <b>Выбрано:</b> {len(selected)}
</div>
<h2>Сводная таблица</h2>
<table><thead><tr><th>#</th><th>Домен</th><th>Название</th><th>Регионы</th><th>Запр.</th><th>Ср.п</th><th>Лучшая</th><th>Структура</th><th>Score</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody></table>
<h2>Карточки</h2>
{''.join(cards)}
<p class="muted">Сгенерировано serp-pipeline · {meta['generated_at']}</p>
</div></body></html>"""


def export_json(selected: list[dict], meta: dict) -> str:
    return json.dumps({"meta": meta, "selected": selected}, ensure_ascii=False, indent=2)


def _esc(s: str) -> str:
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------------------
# Интерактивный документ
# ---------------------------------------------------------------------------

def build_interactive(candidates: list[dict], meta: dict,
                      excluded_sample: list[dict]) -> str:
    data = {"meta": meta, "candidates": candidates, "excluded_sample": excluded_sample}
    data_json = json.dumps(data, ensure_ascii=False)
    # Защита от обрыва </script> внутри данных
    data_json = data_json.replace("</", "<\\/")
    return _TEMPLATE.replace("__DATA_JSON__", data_json)


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Подбор конкурентов — интерактивный выбор</title>
<style>
:root{
  --bg:#f4f6f8; --panel:#fff; --line:#e2e6ea; --ink:#14181d; --muted:#5f6b7a;
  --accent:#0b57d0; --ok:#137333; --warn:#b06000; --danger:#c5221f;
}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Segoe UI",Roboto,Arial,sans-serif;background:var(--bg);color:var(--ink);font-size:14px}
header{background:#101418;color:#fff;padding:16px 20px}
header h1{margin:0;font-size:18px;font-weight:650}
header .sub{color:#9fb0c3;font-size:12px;margin-top:4px}
.wrap{max-width:1240px;margin:0 auto;padding:16px}
.banner{padding:10px 14px;border-radius:8px;margin-bottom:12px;font-size:13px;border:1px solid}
.banner.warn{background:#fff8e1;border-color:#f0d060;color:#6b5200}
.banner.info{background:#e8f0fe;border-color:#c2d7fb;color:#174ea6}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:130px}
.stat b{display:block;font-size:20px}
.stat span{color:var(--muted);font-size:12px}
.controls{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.controls input[type=search]{padding:8px 10px;border:1px solid var(--line);border-radius:8px;min-width:220px;font-size:14px}
.controls select{padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#fff;font-size:14px}
.chip{border:1px solid var(--line);background:#fff;border-radius:999px;padding:6px 12px;cursor:pointer;font-size:13px;user-select:none}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.toggle{display:flex;align-items:center;gap:6px;cursor:pointer;font-size:13px;user-select:none}
.tablewrap{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:auto}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 10px;border-bottom:1px solid #eef1f4;text-align:left;vertical-align:top}
th{background:#f0f3f6;position:sticky;top:0;z-index:2;font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:#445}
tr.row:hover{background:#f7faff;cursor:pointer}
tr.row.sel{background:#e9f3ff}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;white-space:nowrap}
.b-sep{background:#e6f4ea;color:var(--ok)} .b-hub{background:#fef7e0;color:var(--warn)}
.b-home{background:#f1f3f4;color:#5f6b7a} .b-unk{background:#f1f3f4;color:#80868b}
.b-reg{background:#e8f0fe;color:#174ea6;margin-right:4px}
.dom{font-weight:650;color:var(--ink);text-decoration:none}
.dom:hover{text-decoration:underline}
.score{font-weight:700}
.pos{color:var(--muted);font-size:12px;white-space:nowrap}
.detail{background:#fbfcfe}
.detail .inner{padding:6px 4px 10px;font-size:13px;color:#334}
.detail ul{margin:6px 0;padding-left:18px}
.excluded{margin-top:14px}
.excluded details{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.excluded summary{cursor:pointer;font-weight:600}
.excluded table{margin-top:10px;font-size:12px}
.selbar{position:sticky;bottom:0;background:#101418;color:#fff;border-radius:10px;margin-top:14px;padding:12px 16px;display:flex;gap:14px;align-items:center;flex-wrap:wrap;z-index:5}
.selbar .cnt{font-size:15px;font-weight:650}
.selbar .hint{color:#9fb0c3;font-size:12px}
.selbar button{border:0;border-radius:8px;padding:10px 16px;font-size:14px;font-weight:650;cursor:pointer}
.btn-md{background:#34a853;color:#fff} .btn-html{background:#4285f4;color:#fff} .btn-json{background:#5f6368;color:#fff}
.btn-md:disabled,.btn-html:disabled,.btn-json:disabled{opacity:.45;cursor:not-allowed}
.selbar .warnmsg{color:#ffcf70;font-size:13px}
.regcols{display:flex;gap:24px;flex-wrap:wrap;margin:4px 0 10px}
.regcol{min-width:240px;flex:0 1 auto}
.regcol .regh{font-weight:650;font-size:13px;margin-bottom:3px}
.regcol ul{margin:0;padding-left:18px}
ul.pages{list-style:none;padding-left:0;margin:4px 0 10px}
ul.pages li{margin:2px 0}
label.pg{display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer}
label.pg .pgnum{color:var(--muted);font-size:12px;min-width:28px;font-variant-numeric:tabular-nums}
label.pg a{overflow-wrap:anywhere}
label.pg input{cursor:pointer}
.copybox{background:var(--panel);border:1px solid var(--line);border-radius:10px;margin-top:12px;padding:12px 14px}
.copyhead{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.copyhead b{font-size:14px}
.copyhead .copynote{color:var(--muted);font-size:12px}
.btn-copy{margin-left:auto;border:0;border-radius:8px;padding:9px 16px;font-size:13px;font-weight:650;cursor:pointer;background:var(--accent);color:#fff}
.btn-copy.done{background:var(--ok)}
.btn-copy.none{background:#9aa4b2;cursor:not-allowed}
#pickList{width:100%;box-sizing:border-box;min-height:92px;max-height:240px;resize:vertical;
  font-family:ui-monospace,SFMono-Regular,Consolas,"Courier New",monospace;font-size:13px;line-height:1.55;
  padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:#fbfcfd;color:var(--ink)}
#pickList:focus{outline:2px solid rgba(11,87,208,.25);border-color:var(--accent)}
footer{color:var(--muted);font-size:12px;padding:18px 4px 8px;text-align:center}
.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.collapsed-note{color:var(--muted);font-size:12px}
@media (max-width:900px){ .hide-sm{display:none} }
</style>
</head>
<body>
<header>
  <h1>Подбор конкурентов · интерактивный выбор</h1>
  <div class="sub" id="subline"></div>
</header>
<div class="wrap">
  <div id="banners"></div>
  <div class="stats" id="stats"></div>

  <div class="controls">
    <input type="search" id="q" placeholder="Поиск по домену / названию / запросу…">
    <span id="regionChips" style="display:flex;gap:6px;flex-wrap:wrap"></span>
    <select id="structFilter">
      <option value="">Структура: все</option>
      <option value="separate">Отдельные страницы под запросы</option>
      <option value="hub">Хабовая структура</option>
      <option value="homepage">Всё на главной</option>
      <option value="unknown">Не определено</option>
    </select>
    <label class="toggle"><input type="checkbox" id="onlySeparate"> только «отдельные страницы»</label>
    <select id="sort">
      <option value="score">Сортировка: Score ↓</option>
      <option value="avg">Ср. позиция ↑</option>
      <option value="regions">Регионов ↓</option>
      <option value="queries">Запросов ↓</option>
      <option value="domain">Домен A→Z</option>
    </select>
    <button class="chip" id="clearSel" type="button">Сбросить выбор</button>
  </div>

  <div class="tablewrap">
    <table>
      <thead><tr>
        <th style="width:34px">✓</th><th style="width:34px">#</th><th>Домен / название</th>
        <th>Страница в топе</th>
        <th>Регионы</th><th class="hide-sm">Запросы</th><th>Позиции</th>
        <th>Структура публикации</th><th>Score</th>
      </tr></thead>
      <tbody id="tbody"></tbody>
    </table>
  </div>
  <div class="collapsed-note" id="shownNote"></div>

  <div class="excluded">
    <details id="exclBox">
      <summary id="exclSummary"></summary>
      <div id="exclTable"></div>
      <p class="collapsed-note">Эти домены не попадают в кандидаты и в экспорт — по требованию: только конкретные организации, оказывающие услуги, без посредников.</p>
    </details>
  </div>

  <div class="copybox">
    <div class="copyhead">
      <b>Список выбранных доменов</b>
      <span class="copynote" id="copyNote">по одному в строке — готово для вставки в чат с агентом</span>
      <button class="btn-copy none" id="btnCopy" type="button">Скопировать список</button>
    </div>
    <textarea id="pickList" readonly spellcheck="false" placeholder="Отметьте конкурентов галочками — домены появятся здесь, по одному в строке"></textarea>
  </div>

  <div class="selbar">
    <span class="cnt" id="selCnt"></span>
    <span class="warnmsg" id="selWarn"></span>
    <span style="flex:1"></span>
    <button class="btn-md" id="expMd">Экспорт Markdown</button>
    <button class="btn-html" id="expHtml">Экспорт HTML</button>
    <button class="btn-json" id="expJson">JSON</button>
    <span class="hint" id="expHint"></span>
  </div>

  <footer id="footer"></footer>
</div>

<script>
const DATA = __DATA_JSON__;
const META = DATA.meta;
const CANDS = DATA.candidates;
const SEL = new Set();
const PAGES = new Set();   // выбранные страницы: "domain|url"
const openRows = new Set();
let NUM = {};            // номер строки в текущей таблице: domain -> N

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");

/* ---------- мета ---------- */
{
  const eng = META.engines || {};
  const engKeys = Object.keys(eng);
  const engStr = engKeys.length
    ? "движки: " + engKeys.map(k => k + " " + eng[k]).join(" · ")
    : "";
  $("subline").textContent = [
    "источник: " + META.source,
    "ПС: " + META.engine,
    engStr,
    "глубина: " + META.depth,
    META.generated_at
  ].filter(Boolean).join(" · ");
}

{
  const b = [];
  if (META.is_demo) b.push('<div class="banner warn">⚠️ <b>ДЕМО-ДАННЫЕ.</b> Выдача синтетическая — пайплайн прогнан офлайн-источником <code>demo</code>. Для живого среза перезапустите с <code>--source auto</code> (Яндекс→Google-фолбэк), <code>--source xmlriver</code> или <code>--source google_direct</code>.</div>');
  const eng = META.engines || {};
  if (Object.keys(eng).length > 1) {
    b.push('<div class="banner info">ℹ️ Данные собраны двумя движками: ' +
      esc(Object.entries(eng).map(([k,v]) => k + " — " + v + " поз.").join(", ")) +
      '. Неполученные Яндексом запросы добраны Google (фолбэк от CAPTCHA).</div>');
  }
  (META.warnings || []).forEach(w => b.push('<div class="banner warn">⚠️ ' + esc(w) + '</div>'));
  (META.fetch?.notes || []).forEach(n => b.push('<div class="banner info">ℹ️ ' + esc(n) + '</div>'));
  const failed = META.fetch?.failed || [];
  if (failed.length) b.push('<div class="banner warn">⚠️ Не удалось получить ' + failed.length + ' запрос(ов) выдачи — данные по ним отсутствуют (честно, без подстановок). <span class="mono">' + esc(failed.slice(0,6).map(f=>f.region+": "+f.query+" → "+f.reason).join("; ")) + (failed.length>6?" …":"") + '</span></div>');
  $("banners").innerHTML = b.join("");
}

{
  const c = META.counts;
  $("stats").innerHTML = [
    ["Кандидатов", c.candidates, "после фильтрации посредников"],
    ["Исключено URL-позиций", c.excluded_urls, "агрегаторы, карты, площадки…"],
    ["Запросов × регионы", META.queries.length + " × " + META.regions.length, "глубина " + META.depth],
    ["Порог выбора", META.selection.min + "–" + META.selection.max, "конкурентов на выгрузку"]
  ].map(([k,v,s]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(k)} · ${esc(s)}</span></div>`).join("");
}

/* ---------- фильтры ---------- */
let activeRegions = new Set(META.regions.map(r=>r.id));
$("regionChips").innerHTML = META.regions.map(r =>
  `<span class="chip on" data-r="${esc(r.id)}" title="lr=${r.lr}">${esc(r.name)}</span>`).join("");
$("regionChips").addEventListener("click", e => {
  const chip = e.target.closest(".chip"); if(!chip) return;
  const id = chip.dataset.r;
  if (activeRegions.has(id)) { activeRegions.delete(id); chip.classList.remove("on"); }
  else { activeRegions.add(id); chip.classList.add("on"); }
  render();
});
["q","structFilter","onlySeparate","sort"].forEach(id => $(id).addEventListener("input", render));
$("clearSel").addEventListener("click", () => { SEL.clear(); render(); });

function visibleRegions(c){ return Object.keys(c.regions).filter(r => activeRegions.has(r)); }

function filtered(){
  const q = $("q").value.trim().toLowerCase();
  const st = $("structFilter").value;
  const onlySep = $("onlySeparate").checked;
  let list = CANDS.filter(c => {
    if (visibleRegions(c).length === 0) return false;
    if (st && c.structure !== st) return false;
    if (onlySep && c.structure !== "separate") return false;
    if (!q) return true;
    const hay = (c.domain + " " + (c.title||"") + " " + Object.keys(c.queries).join(" ")).toLowerCase();
    return hay.includes(q);
  });
  const s = $("sort").value;
  list.sort((a,b) => {
    if (s==="score") return b.score - a.score || a.domain.localeCompare(b.domain);
    if (s==="avg")   return a.avg_pos - b.avg_pos || b.score - a.score;
    if (s==="regions") return b.regions_count - a.regions_count || b.score - a.score;
    if (s==="queries") return b.queries_count - a.queries_count || b.score - a.score;
    return a.domain.localeCompare(b.domain);
  });
  return list;
}

function structBadge(c){
  const cls = {separate:"b-sep",hub:"b-hub",homepage:"b-home",unknown:"b-unk"}[c.structure] || "b-unk";
  const label = {separate:"отдельные страницы",hub:"хаб",homepage:"главная",unknown:"?"}[c.structure] || "?";
  return `<span class="badge ${cls}" title="${esc(c.structure_note||"")}">${label}</span>`;
}

function render(){
  const list = filtered();
  NUM = {}; list.forEach((c, i) => { NUM[c.domain] = i + 1; });
  const maxSel = META.selection.max, minSel = META.selection.min;
  const rows = list.map((c, i) => {
    const sel = SEL.has(c.domain);
    const dis = !sel && SEL.size >= maxSel;
    const regs = visibleRegions(c).map(rid => {
      const pos = c.regions[rid] || [];
      const best = Math.min(...pos);
      return `<span class="badge b-reg" title="позиции: ${esc([...new Set(pos)].sort((a,b)=>a-b).join(", "))}">${esc(regionName(rid))} · ${best}</span>`;
    }).join("");
    const detail = openRows.has(c.domain) ? detailHtml(c, i+1) : "";
    const pageUrl = c.best_url || ("https://" + c.domain);
    return `<tr class="row ${sel?"sel":""}" data-d="${esc(c.domain)}">
      <td><input type="checkbox" data-cb="${esc(c.domain)}" ${sel?"checked":""} ${dis?"disabled":""}></td>
      <td>${i+1}</td>
      <td><a class="dom" href="https://${esc(c.domain)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc(c.domain)}</a>
          <div class="collapsed-note">${esc((c.title||"").slice(0,90))}</div></td>
      <td><a class="mono" href="${esc(pageUrl)}" target="_blank" rel="noopener" title="${esc(pageUrl)}" onclick="event.stopPropagation()">${esc(pathShort(pageUrl))} ↗</a></td>
      <td>${regs}</td>
      <td class="hide-sm">${c.queries_count}<div class="pos">топ-3: ${c.top3_count}</div></td>
      <td class="pos">ср ${c.avg_pos}<br>лучш ${c.best_pos}</td>
      <td>${structBadge(c)}</td>
      <td class="score">${c.score}</td>
    </tr>${detail}`;
  }).join("");
  $("tbody").innerHTML = rows || `<tr><td colspan="8" class="collapsed-note" style="padding:18px">Ничего не найдено — снимите фильтры или измените запрос поиска.</td></tr>`;
  $("shownNote").textContent = `Показано ${list.length} из ${CANDS.length} кандидатов`;
  updateSelBar();
}

function regionName(rid){ const r = META.regions.find(x=>x.id===rid); return r?r.name:rid; }

function pathShort(u){
  try{
    const x = new URL(u);
    const p = (x.pathname || "/").replace(/\/$/,"") || "/";
    return p === "/" ? x.hostname : p;
  }catch(e){ return u; }
}

function detailHtml(c, n){
  const best = c.best_url || ("https://" + c.domain);
  // позиции по запросам внутри каждого города — колонками
  let qBlocks = "";
  const rq = c.region_queries || null;
  if (rq && Object.keys(rq).length){
    qBlocks = `<div class="regcols">${Object.entries(rq).map(([rid, qmap]) => {
      const items = Object.entries(qmap).sort((a,b)=>a[1].pos-b[1].pos).map(([q,v]) =>
        `<li><b>${v.pos}.</b> <a href="${esc(v.url)}" target="_blank" rel="noopener" title="${esc(v.url)}">${esc(q)} ↗</a></li>`).join("");
      return `<div class="regcol"><div class="regh">${esc(regionName(rid))}</div><ul>${items}</ul></div>`;
    }).join("")}</div>`;
  } else {
    const qu = c.query_urls || {};
    const qs = Object.entries(c.queries).sort((a,b)=>a[1]-b[1]).map(([q,p]) => {
      const u = qu[q];
      return u ? `<li><b>${p}.</b> <a href="${esc(u)}" target="_blank" rel="noopener">${esc(q)} ↗</a></li>`
               : `<li><b>${p}.</b> ${esc(q)}</li>`;
    }).join("");
    qBlocks = `<ul>${qs}</ul>`;
  }
  const pages = (c.sample_urls || []).slice(0, 6);
  const urls = pages.map((u, k) => {
    const key = c.domain + "|" + u;
    const on = PAGES.has(key) ? "checked" : "";
    const same = shortOf(u) === shortOf(best);
    return `<li><label class="pg" title="${same ? "совпадает с основной страницей домена — в списке идёт строкой " + n : ""}">` +
           `<input type="checkbox" data-pg="${esc(key)}" ${on}>` +
           `<span class="pgnum">${n}.${k+1}</span>` +
           `<a href="${esc(u)}" target="_blank" rel="noopener" class="mono" onclick="event.stopPropagation()">${esc(u)}</a></label></li>`;
  }).join("");
  const regs = Object.entries(c.regions).map(([rid,pos]) =>
    `<li><b>${esc(regionName(rid))}:</b> поз. ${[...new Set(pos)].sort((a,b)=>a-b).join(", ")}</li>`).join("");
  return `<tr class="detail"><td colspan="9"><div class="inner">
    <b>Проверить самому:</b> <a href="${esc(best)}" target="_blank" rel="noopener" class="mono">${esc(best)}</a><br>
    <b>Как публикует страницы:</b> ${esc(c.structure_note || "нет описания")}<br>
    <b>Структура:</b> ${structBadge(c)}
    ${urls ? `<div class="collapsed-note">Примеры страниц в выдаче (отметьте нужные для скачивания):</div><ul class="pages">${urls}</ul>` : ""}
    <div class="collapsed-note">Позиции по запросам по городам (кликабельно):</div>${qBlocks}
  </div></td></tr>`;
}

$("tbody").addEventListener("click", e => {
  const pcb = e.target.closest("input[data-pg]");
  if (pcb){
    const key = pcb.dataset.pg, d = key.split("|")[0];
    if (pcb.checked){
      PAGES.add(key);
      if (!SEL.has(d) && SEL.size < META.selection.max) SEL.add(d);   // страница тянет домен
    } else {
      PAGES.delete(key);
    }
    render(); return;
  }
  const cb = e.target.closest("input[type=checkbox]");
  if (cb){
    const d = cb.dataset.cb;
    if (cb.checked){ if (SEL.size < META.selection.max) SEL.add(d); }
    else SEL.delete(d);
    render(); return;
  }
  const row = e.target.closest("tr.row"); if(!row) return;
  const d = row.dataset.d;
  if (openRows.has(d)) openRows.delete(d); else openRows.add(d);
  render();
});

function updateSelBar(){
  const min = META.selection.min, max = META.selection.max;
  $("selCnt").textContent = `Выбрано: ${SEL.size} / ${min}–${max}`;
  let warn = "";
  if (SEL.size > 0 && SEL.size < min) warn = `минимум ${min} — выберите ещё ${min - SEL.size}`;
  else if (SEL.size >= min && SEL.size <= max) warn = "✓ можно выгружать";
  else if (SEL.size === 0) warn = `отметьте ${min}–${max} конкурентов`;
  $("selWarn").textContent = warn;
  const ok = SEL.size >= min && SEL.size <= max;
  $("expMd").disabled = !ok; $("expHtml").disabled = !ok; $("expJson").disabled = !ok;
  $("expHint").textContent = ok ? "файлы сохранятся в «Загрузки»" : "";
  // быстрый экспорт: домены и отмеченные страницы для вставки в чат
  const ta = $("pickList");
  if (ta) ta.value = SEL.size ? pickListText() : "";
  $("btnCopy").classList.toggle("none", SEL.size === 0);
  try{ localStorage.setItem("serp_sel", JSON.stringify([...SEL])); }catch(e){}
  try{ localStorage.setItem("serp_pages", JSON.stringify([...PAGES])); }catch(e){}
}

/* ---------- экспорт ---------- */
function selectedList(){
  return [...SEL].map(d => CANDS.find(c=>c.domain===d)).filter(Boolean);
}
/* ---------- текст для копирования: домены и отмеченные страницы ---------- */
function shortOf(u){
  try{
    const x = new URL(u);
    const p = (x.pathname || "/").replace(/\/+$/, "");
    return x.hostname.replace(/^www\./,"") + p;
  }catch(e){ return String(u).replace(/^https?:\/\//,"").replace(/\/+$/,""); }
}
function pickListText(){
  const lines = ["Список выбранных доменов:"];
  CANDS.forEach((c, idx) => {
    if (!SEL.has(c.domain)) return;
    const n = NUM[c.domain] || idx + 1;
    const best = c.best_url || ("https://" + c.domain);
    lines.push(`${n}. ${shortOf(best)}`);
    (c.sample_urls || []).forEach((u, k) => {
      if (!PAGES.has(c.domain + "|" + u)) return;
      if (shortOf(u) === shortOf(best)) return;        // тот же адрес, что и в строке домена
      lines.push(`${n}.${k+1} ${shortOf(u)}`);
    });
  });
  return lines.join("\n");
}
function stamp(){ return (META.generated_at||"").slice(0,10); }
function download(name, text, mime){
  const blob = new Blob([text], {type: mime + ";charset=utf-8"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click();
  setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function metaLines(){
  const regions = META.regions.map(r=>`${r.name} (lr=${r.lr})`).join(", ");
  return {regions};
}
function toMarkdown(sel){
  const m = META, L = [];
  L.push(`# Конкуренты — выгрузка от ${m.generated_at}` + (m.is_demo ? " ⚠️ **ДЕМО-ДАННЫЕ**" : ""));
  L.push("");
  L.push(`- **Источник:** \`${m.source}\` · **ПС:** ${m.engine} · **Глубина выдачи:** ${m.depth}`);
  L.push(`- **Регионы:** ${metaLines().regions}`);
  L.push(`- **Запросы (${m.queries.length}):** ${m.queries.join("; ")}`);
  L.push(`- **Кандидатов после фильтрации:** ${m.counts.candidates} · исключено URL-позиций посредников: ${m.counts.excluded_urls}`);
  L.push(`- **Выбрано конкурентов:** ${sel.length}`);
  L.push("");
  L.push("## Сводная таблица");
  L.push("");
  L.push("| # | Домен | Название | Регионы | Запросов | Ср. поз. | Лучшая | Структура страниц | Score |");
  L.push("|---|-------|----------|---------|----------|----------|--------|--------------------|-------|");
  sel.forEach((c,i) => {
    const regs = Object.keys(c.regions).map(regionName).join(", ");
    const title = (c.title||"—").replace(/\|/g,"\\|").slice(0,60);
    const link = c.best_url || ("https://" + c.domain);
    L.push(`| ${i+1} | [${c.domain}](${link}) | ${title} | ${regs} | ${c.queries_count} | ${c.avg_pos} | ${c.best_pos} | ${structLabel(c)} | ${c.score} |`);
  });
  L.push("");
  L.push("## Карточки конкурентов");
  L.push("");
  sel.forEach((c,i) => {
    L.push(`### ${i+1}. ${c.domain}` + (c.title ? ` — ${c.title}` : ""));
    L.push("");
    const best = c.best_url || ("https://" + c.domain);
    L.push(`- **Страница для проверки:** [${best}](${best})`);
    const regs = Object.entries(c.regions).map(([rid,pos]) =>
      `${regionName(rid)} (поз. ${[...new Set(pos)].sort((a,b)=>a-b).join(", ")})`).join("; ");
    L.push(`- **Регионы в выдаче:** ${regs}`);
    L.push(`- **Покрытие запросов:** ${c.queries_count}, ср. позиция ${c.avg_pos}, лучшая ${c.best_pos}, топ-3: ${c.top3_count}`);
    L.push(`- **Структура публикации:** ${structLabel(c)}`);
    if (c.structure_note) L.push(`  - ${c.structure_note}`);
    if ((c.sample_urls||[]).length){
      L.push("- **Примеры страниц в выдаче:**");
      c.sample_urls.forEach(u => L.push(`  - ${u}`));
    }
    L.push("- **Позиции по запросам (кликабельно):**");
    const qu = c.query_urls || {};
    Object.entries(c.queries).sort((a,b)=>a[1]-b[1]).forEach(([q,p]) => {
      const u = qu[q];
      L.push(u ? `  - ${p}. [${q}](${u})` : `  - ${p}. ${q}`);
    });
    L.push("");
  });
  return L.join("\n");
}
function structLabel(c){
  return {separate:"Отдельные страницы под запросы",hub:"Хабовая структура (разделы)",
          homepage:"Всё на главной",unknown:"Не определено"}[c.structure] || c.structure;
}
function toHtml(sel){
  const m = META;
  const demo = m.is_demo ? '<div class="banner warn">⚠️ ДЕМО-ДАННЫЕ: синтетическая выдача.</div>' : "";
  const rows = sel.map((c,i)=>{
    const best = c.best_url || ("https://" + c.domain);
    return `<tr><td>${i+1}</td><td><a href="${esc(best)}">${esc(c.domain)}</a></td>
    <td>${esc((c.title||"").slice(0,80))}</td><td>${Object.keys(c.regions).map(regionName).join(", ")}</td>
    <td>${c.queries_count}</td><td>${c.avg_pos}</td><td>${c.best_pos}</td><td>${esc(structLabel(c))}</td><td>${c.score}</td></tr>`;
  }).join("");
  const cards = sel.map((c,i)=>{
    const best = c.best_url || ("https://" + c.domain);
    const qu = c.query_urls || {};
    const qs = Object.entries(c.queries).sort((a,b)=>a[1]-b[1]).map(([q,p])=>{
      const u = qu[q];
      return u ? `<li><b>${p}.</b> <a href="${esc(u)}">${esc(q)}</a></li>` : `<li><b>${p}.</b> ${esc(q)}</li>`;
    }).join("");
    const urls = (c.sample_urls||[]).map(u=>`<li><a href="${esc(u)}">${esc(u)}</a></li>`).join("");
    return `<section class="card"><h3>${i+1}. <a href="${esc(best)}">${esc(c.domain)}</a></h3><p class="muted">${esc(c.title||"")}</p>
      <ul><li><b>Страница для проверки:</b> <a href="${esc(best)}" class="mono">${esc(best)}</a></li>
      <li><b>Регионы:</b> ${esc(Object.entries(c.regions).map(([rid,pos])=>regionName(rid)+": "+[...new Set(pos)].sort((a,b)=>a-b).join(", ")).join("; "))}</li>
      <li><b>Покрытие:</b> ${c.queries_count} запросов · ср. ${c.avg_pos} · лучшая ${c.best_pos} · топ-3: ${c.top3_count} · score ${c.score}</li>
      <li><b>Структура:</b> ${esc(structLabel(c))}${c.structure_note?" — "+esc(c.structure_note):""}</li></ul>
      ${urls?`<p class="muted">Примеры страниц:</p><ul class="urls">${urls}</ul>`:""}
      <details><summary>Позиции по запросам (кликабельно)</summary><ol>${qs}</ol></details></section>`;
  }).join("");
  return `<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Конкуренты — ${stamp()}</title><style>
body{font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1b1f24}
.wrap{max-width:1080px;margin:0 auto;padding:24px}h1{font-size:24px}
.banner{padding:10px 14px;border-radius:8px;margin:12px 0;font-size:14px;background:#fff3cd;border:1px solid #ffe08a}
.meta{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:14px 18px;font-size:14px;line-height:1.6}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e3e6ea;border-radius:10px;overflow:hidden;font-size:14px}
th,td{padding:8px 10px;border-bottom:1px solid #eef1f4;text-align:left}th{background:#f0f2f5}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:16px 20px;margin:14px 0}
.card h3{margin:0 0 4px}.muted{color:#667}.urls{font-size:13px;word-break:break-all}a{color:#0b57d0}</style>
</head><body><div class="wrap"><h1>Конкуренты — выгрузка от ${esc(m.generated_at)}</h1>${demo}
<div class="meta"><b>Источник:</b> ${esc(m.source)} · <b>ПС:</b> ${esc(m.engine)} · <b>Глубина:</b> ${m.depth}<br>
<b>Регионы:</b> ${esc(metaLines().regions)}<br>
<b>Запросы (${m.queries.length}):</b> ${esc(m.queries.join("; "))}<br>
<b>Кандидатов:</b> ${m.counts.candidates} · <b>Исключено URL-позиций:</b> ${m.counts.excluded_urls} · <b>Выбрано:</b> ${sel.length}</div>
<h2>Сводная таблица</h2><table><thead><tr><th>#</th><th>Домен</th><th>Название</th><th>Регионы</th><th>Запр.</th><th>Ср.п</th><th>Лучшая</th><th>Структура</th><th>Score</th></tr></thead><tbody>${rows}</tbody></table>
<h2>Карточки</h2>${cards}<p class="muted">Сгенерировано serp-pipeline · ${esc(m.generated_at)}</p></div></body></html>`;
}
function toJson(sel){
  return JSON.stringify({meta: META, selected: sel}, null, 2);
}

$("expMd").addEventListener("click", () => download(`competitors-selected-${stamp()}.md`, toMarkdown(selectedList()), "text/markdown"));
$("expHtml").addEventListener("click", () => download(`competitors-selected-${stamp()}.html`, toHtml(selectedList()), "text/html"));
$("expJson").addEventListener("click", () => download(`competitors-selected-${stamp()}.json`, toJson(selectedList()), "application/json"));

/* ---------- быстрое копирование списка доменов ---------- */
function selectList(){
  const ta = $("pickList");
  ta.removeAttribute("readonly");
  ta.focus(); ta.select();
  if (ta.setSelectionRange) ta.setSelectionRange(0, ta.value.length);
  ta.setAttribute("readonly","readonly");
}
function legacyCopy(){
  try{ selectList(); return document.execCommand("copy") === true; }
  catch(e){ return false; }
}
function flashCopy(ok, text){
  const btn = $("btnCopy");
  btn.textContent = text;
  btn.classList.toggle("done", !!ok);
  setTimeout(()=>{ btn.textContent = "Скопировать список"; btn.classList.remove("done"); }, 2000);
}
$("btnCopy").addEventListener("click", () => {
  const btn = $("btnCopy"), text = ($("pickList").value || "").trim();
  if (!text){
    btn.textContent = "Сначала отметьте конкурентов";
    setTimeout(()=>{ btn.textContent = "Скопировать список"; }, 1800);
    return;
  }
  // 1) синхронный путь по жесту пользователя (работает и на file://)
  if (legacyCopy()){ flashCopy(true, "Скопировано!"); return; }
  // 2) Clipboard API (если браузер разрешает)
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text)
      .then(()=>flashCopy(true, "Скопировано!"))
      .catch(()=>{ selectList(); flashCopy(false, "Нажмите Ctrl+C"); });
    return;
  }
  // 3) последний рубеж: список выделен, остаётся нажать Ctrl+C
  selectList();
  flashCopy(false, "Нажмите Ctrl+C");
});

/* ---------- исключённые ---------- */
{
  const sum = META.excluded_summary || [];
  const total = META.counts.excluded_urls;
  $("exclSummary").textContent = `Исключено из кандидатов: ${total} URL-позиций посредников (${sum.length} категорий) — агрегаторы, карты, площадки, посредники, медиа`;
  if (!sum.length){ $("exclTable").innerHTML = '<p class="collapsed-note">Ничего не исключено.</p>'; }
  else {
    $("exclTable").innerHTML = `<table><thead><tr><th>Категория</th><th>URL-позиций</th><th>Домены</th></tr></thead><tbody>` +
      sum.map(s=>`<tr><td>${esc(s.label)}</td><td>${s.count}</td><td class="mono">${esc(s.domains.slice(0,12).join(", "))}${s.domains.length>12?" …":""}</td></tr>`).join("") +
      `</tbody></table>`;
  }
}

/* ---------- восстановление выбора ---------- */
try{
  const saved = JSON.parse(localStorage.getItem("serp_sel") || "[]");
  saved.forEach(d => { if (CANDS.some(c=>c.domain===d) && SEL.size < META.selection.max) SEL.add(d); });
}catch(e){}
try{
  const savedPages = JSON.parse(localStorage.getItem("serp_pages") || "[]");
  savedPages.forEach(k => { if (CANDS.some(c=>k.startsWith(c.domain + "|"))) PAGES.add(k); });
}catch(e){}

$("footer").textContent = `serp-pipeline · данные встроены в файл · выгрузка ${META.generated_at}`;
render();
</script>
</body>
</html>
"""


def write_interactive(path, candidates: list[dict], meta: dict, excluded_sample: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_interactive(candidates, meta, excluded_sample), encoding="utf-8")
