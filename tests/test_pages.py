"""Смоук-тест шага fetch-pages: HTML→Markdown, имена файлов, фильтры.

Сеть не используется: загрузка подменяется заглушкой. Код сбора выдачи
(run/export/doctor) этот файл не трогает.
"""
from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serp_pipeline import pages  # noqa: E402

SAMPLE = """<html lang="ru"><head><title>Волосковая техника бровей</title>
<meta name="description" content="описание страницы">
<link rel="canonical" href="https://example.ru/p/"></head>
<body>
<header><a href="/">Лого</a><nav><a href="/menu">Меню</a></nav></header>
<main>
  <h1>Волосковая техника бровей</h1>
  <p>Абзац с <a href="/cena">ценой</a> и <strong>жирным</strong>.</p>
  <h2>Цены</h2>
  <table><tr><th>Услуга</th><th>Цена</th></tr>
         <tr><td>Брови</td><td>250 BYN</td></tr></table>
  <ul><li>Пункт 1</li><li>Пункт 2<ul><li>Подпункт</li></ul></li></ul>
  <blockquote>Цитата из отзыва</blockquote>
  <pre>code sample</pre>
  <p>Незакрытый абзац
  <p>Второй абзац
</main>
<footer>© 2026 Студия</footer>
<script>var secret = 1;</script>
</body></html>"""


def test_markdown_content():
    md, meta = pages.html_to_markdown(SAMPLE, "https://example.ru/p/")
    assert "# Волосковая техника бровей" in md, "нет заголовка h1"
    assert "## Цены" in md, "нет h2"
    assert "[ценой](https://example.ru/cena)" in md, "ссылка не абсолютная"
    assert "**жирным**" in md, "потеряно выделение"
    assert "| Услуга | Цена |" in md, "таблица не собрана"
    assert "  - Подпункт" in md, "вложенный список не вложен"
    assert "> Цитата из отзыва" in md, "цитата не оформлена"
    assert "```" in md and "code sample" in md, "код не оформлен"
    assert "Второй абзац" in md, "незакрытый <p> проглочен"
    assert "secret" not in md, "скрипт попал в текст"
    assert "Лого" not in md and "Меню" not in md, "шапка/меню попали в текст"
    assert "© 2026" not in md, "подвал попал в текст"
    assert meta["title"] == "Волосковая техника бровей"
    assert meta["description"] == "описание страницы"
    assert meta["canonical"] == "https://example.ru/p/"
    assert meta["h1"] == "Волосковая техника бровей"
    assert meta["words"] > 10
    print("✅ test_markdown_content")


def _args(tmp: Path, **kw):
    base = dict(
        out=str(tmp), pages_dir=str(tmp / "pages"), config=None,
        selection=str(tmp / "selection.json"), only=None,
        timeout=5.0, delay=0.0, retries=1, max_bytes=5_000_000,
        ignore_robots=True, strict_tls=False,
    )
    base.update(kw)
    return types.SimpleNamespace(**base)


def test_fetch_files_and_filters():
    tmp = Path(tempfile.mkdtemp())
    selection = {
        "meta": {"is_demo": False},
        "selected": [
            {"domain": "example.ru", "best_url": "https://example.ru/p/"},
            {"domain": "example.ru", "best_url": "https://example.ru/p2/"},
            {"domain": "yandex.ru", "best_url": "https://yandex.ru/search/?text=x"},
            {"domain": "103.by", "best_url": "https://103.by/company/x"},
            {"domain": "redsale.by", "best_url": "https://redsale.by/x"},
            {"domain": "vk.com", "best_url": "https://vk.com/wall-1"},
        ],
    }
    (tmp / "selection.json").write_text(json.dumps(selection, ensure_ascii=False), encoding="utf-8")

    calls = []

    def fake_get(url, timeout, max_bytes, ua=pages.USER_AGENT, insecure=False):
        calls.append(url)
        return 200, {"Content-Type": "text/html; charset=utf-8"}, SAMPLE.encode("utf-8"), url

    pages._http_get = fake_get  # подмена сети
    code = pages.run(_args(tmp))
    assert code == 0, "шаг завершился ошибкой"

    names = sorted(p.name for p in (tmp / "pages").iterdir() if p.suffix in (".md", ".html"))
    assert "example.ru.md" in names and "example.ru.html" in names, names
    assert "example.ru-2.md" in names, f"дубль домена не переименован: {names}"
    assert not any(n.startswith("yandex") for n in names), "Яндекс скачан"
    assert not any(n.startswith("103.by") for n in names), "103.by скачан"
    assert not any(n.startswith("redsale") for n in names), "Redsale скачан"
    assert not any(n.startswith("vk.com") for n in names), "VK скачан"
    assert len(calls) == 2, f"лишние запросы: {calls}"

    index = json.loads((tmp / "pages" / "index.json").read_text(encoding="utf-8"))
    assert index["summary"] == {"ok": 2, "skipped": 4, "failed": 0}, index["summary"]
    md = (tmp / "pages" / "example.ru.md").read_text(encoding="utf-8")
    assert md.startswith("---\n"), "нет front matter"
    assert 'domain: "example.ru"' in md
    assert "source_html: \"example.ru.html\"" in md
    print("✅ test_fetch_files_and_filters")


def test_pasted_list():
    text = """Список выбранных доменов:
1. permanent-barishni.by/ceny
1.2 permanent-barishni.by/blog/hairstrokes
3.4 example.ru/a/b
example.ru/a/b
5 vk.com
"""
    entries = pages.parse_pasted_list(text)
    urls = [e["url"] for e in entries]
    assert urls == [
        "https://permanent-barishni.by/ceny",
        "https://permanent-barishni.by/blog/hairstrokes",
        "https://example.ru/a/b",
        "https://vk.com/",
    ], urls
    assert [e["domain"] for e in entries][:2] == ["permanent-barishni.by", "permanent-barishni.by"]
    assert pages.page_name("permanent-barishni.by", "https://permanent-barishni.by/ceny") == \
        "permanent-barishni.by__ceny"
    assert pages.page_name("example.ru", "https://example.ru/") == "example.ru"
    assert pages.page_name("example.ru", "https://example.ru/a/b/") == "example.ru__a-b"
    print("✅ test_pasted_list")


def test_friendly_names():
    assert pages._safe_name("example.ru") == "example.ru"
    assert pages._safe_name("sub.domain.by") == "sub.domain.by"
    assert pages._safe_name("a b*c.ru") == "a_b_c.ru", pages._safe_name("a b*c.ru")
    print("✅ test_friendly_names")


if __name__ == "__main__":
    test_markdown_content()
    test_friendly_names()
    test_pasted_list()
    test_fetch_files_and_filters()
    print("Все тесты fetch-pages прошли.")
