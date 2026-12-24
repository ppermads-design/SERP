"""Скачивание полных страниц конкурентов из готового selection.

Отдельный шаг: сбор выдачи не затрагивается. На вход — `out/selection.json`
(результат `python3 -m serp_pipeline export`), на выход — для каждого домена
исходник страницы `.html` и текстовая разметка `.md` для SEO-анализа.

Раскладка:

    out/pages/
        yudinastudio.ru.html     — исходный HTML (байты как отдал сервер)
        yudinastudio.ru.md       — заголовки/абзацы/списки/таблицы/ссылки в Markdown
        index.json               — журнал: что скачано, что пропущено и почему

Домены из blocklist (Яндекс, 103.by, соцсети, Redsale и прочие посредники)
не скачиваются — даже если попали в selection.robots.txt соблюдается
(отключается флагом --ignore-robots).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from . import blocklist as blocklist_mod
from .config import load_config

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}

# Теги, содержимое которых в текст не попадает.
JUNK_TAGS = {
    "script", "style", "noscript", "svg", "iframe", "form", "select", "textarea",
    "button", "template", "canvas", "video", "audio", "object", "embed", "map",
    "dialog", "input", "label",
}

# Классы/id, которые почти всегда мусор (куки, меню, всплывашки).
JUNK_ATTR_RE = re.compile(
    r"(cookie|consent|gdpr|popup|modal|breadcrumb|sidebar|navbar|menu|footer|"
    r"subscribe|social|share|widget|advert|promo|callback|messenger|chat-|"
    r"topbar|toolbar|banner|hamburger)",
    re.I,
)

BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "details", "div", "dl", "dt",
    "dd", "figcaption", "figure", "footer", "header", "h1", "h2", "h3", "h4",
    "h5", "h6", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "summary",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul", "br",
}

# Неявно закрываемые теги: <p><p>, <li><li>, <td><td> …
AUTO_CLOSE = {
    "p": {"p", "div", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "section", "article"},
    "li": {"li"},
    "td": {"td", "th"},
    "th": {"td", "th"},
    "tr": {"tr"},
    "option": {"option"},
    "dt": {"dt", "dd"},
    "dd": {"dt", "dd"},
    # блочные теги закрывают незакрытый <p> перед собой
    "div": {"p"},
    "section": {"p"},
    "article": {"p"},
    "table": {"p"},
    "ul": {"p"},
    "ol": {"p"},
    "blockquote": {"p"},
    "pre": {"p"},
    "figure": {"p"},
}

# Теги, которые не мешают автозакрытию (строчное форматирование).
INLINE_OK = {
    "a", "span", "b", "i", "em", "strong", "small", "sup", "sub", "code", "u",
    "s", "mark", "font", "abbr", "time", "ins", "del",
}


# ---------------------------------------------------------------- дерево HTML

class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict | None = None, parent: "Node | None" = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list = []
        self.parent = parent

    def text(self) -> str:
        parts = []
        for ch in self.children:
            if isinstance(ch, str):
                parts.append(ch)
            elif ch.tag not in JUNK_TAGS:
                parts.append(ch.text())
        return " ".join(p for p in parts if p)

    def find_all(self, tag: str) -> list["Node"]:
        out = []
        for ch in self.children:
            if isinstance(ch, Node):
                if ch.tag == tag:
                    out.append(ch)
                out.extend(ch.find_all(tag))
        return out

    def first(self, tag: str) -> "Node | None":
        for ch in self.children:
            if isinstance(ch, Node):
                if ch.tag == tag:
                    return ch
                got = ch.first(tag)
                if got is not None:
                    return got
        return None


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack = [self.root]

    def _top(self) -> Node:
        return self.stack[-1]

    def _close_to(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in AUTO_CLOSE:
            limits = AUTO_CLOSE[tag]
            # Закрываем незакрытый одноуровневый тег, но только если между ним
            # и текущим нет контейнера (иначе снесём <table><tr><th>…).
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag in limits:
                    if all(n.tag in INLINE_OK for n in self.stack[i + 1:]):
                        del self.stack[i:]
                    break
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self._top())
        self._top().children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self._top())
        self._top().children.append(node)

    def handle_endtag(self, tag):
        self._close_to(tag.lower())

    def handle_data(self, data):
        if data:
            self._top().children.append(data)


def _is_junk(node: Node) -> bool:
    if node.tag in JUNK_TAGS:
        return True
    # обвязки страницы: навигация, подвал, боковые блоки — всегда мимо,
    # а <header> оставляем, если он держит заголовок статьи
    if node.tag in ("nav", "footer", "aside"):
        return True
    if node.tag == "header":
        if node.parent is not None and node.parent.tag in ("article", "main"):
            return False
        if node.find_all("h1") or node.find_all("h2"):
            return False
        return True
    attrs = " ".join(f"{k} {v}" for k, v in node.attrs.items())
    if attrs and JUNK_ATTR_RE.search(attrs) and node.tag not in ("h1", "h2", "h3"):
        return True
    return False


def _prune(node: Node) -> None:
    kept = []
    for ch in node.children:
        if isinstance(ch, str):
            kept.append(ch)
            continue
        if _is_junk(ch):
            continue
        _prune(ch)
        kept.append(ch)
    node.children = kept


def _depth(node: Node) -> int:
    d = 0
    cur = node
    while cur.parent is not None:
        d += 1
        cur = cur.parent
    return d


def _pick_content_root(root: Node) -> Node:
    """Найти контейнер с основным текстом.

    Берём самый глубокий элемент, который держит ≥60% текста страницы:
    так отсекаются шапка/подвал/боковые колонки, но не теряется сам контент.
    Если такого нет — вся страница целиком.
    """
    body = root.first("body") or root
    total = len(body.text().strip())
    if total < 500:
        return body
    best: Node | None = None
    best_depth = -1
    for tag in ("article", "main", "div", "section"):
        for n in body.find_all(tag):
            if len(n.text().strip()) < 0.6 * total:
                continue
            d = _depth(n)
            if d > best_depth:
                best, best_depth = n, d
    return best if best is not None else body


# ------------------------------------------------------- HTML → Markdown

def _collapse(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u200b", "")
    return re.sub(r"[ \t\r\f\v]+", " ", text)


def _abs_url(href: str, base: str) -> str:
    href = (href or "").strip()
    if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
        return ""
    try:
        return urllib.parse.urljoin(base, href)
    except ValueError:
        return ""


def _inline(node: Node, base: str) -> str:
    """Строчная разметка: текст + ссылки + картинки + выделения."""
    out = []
    for ch in node.children:
        if isinstance(ch, str):
            out.append(_collapse(ch))
            continue
        tag = ch.tag
        if tag in JUNK_TAGS:
            continue
        if tag == "br":
            out.append(" ")
        elif tag == "img":
            src = _clean_img(ch)
            if src:
                out.append(f"![]({_abs_url(src, base) or src})")
        elif tag == "a":
            href = _abs_url(ch.attrs.get("href", ""), base)
            text = _collapse(" ".join(_inline_parts(ch, base))).strip()
            if not text:
                text = href
            out.append(f"[{text}]({href})" if href else text)
        elif tag in ("strong", "b"):
            text = _collapse(" ".join(_inline_parts(ch, base))).strip()
            out.append(f"**{text}**" if text else "")
        elif tag in ("em", "i"):
            text = _collapse(" ".join(_inline_parts(ch, base))).strip()
            out.append(f"*{text}*" if text else "")
        elif tag == "code":
            text = _collapse(ch.text()).strip()
            out.append(f"`{text}`" if text else "")
        elif tag in BLOCK_TAGS:
            text = _collapse(" ".join(_inline_parts(ch, base))).strip()
            if text:
                out.append(text)
        else:
            parts = _inline_parts(ch, base)
            text = _collapse(" ".join(parts)).strip()
            if text:
                out.append(text)
    return "".join(out)


def _inline_parts(node: Node, base: str) -> list[str]:
    out = []
    for ch in node.children:
        if isinstance(ch, str):
            out.append(_collapse(ch))
        elif ch.tag not in JUNK_TAGS:
            out.append(_inline(ch, base))
    return out


def _clean_img(node: Node) -> str:
    for key in ("data-src", "data-lazy-src", "data-original", "src"):
        val = (node.attrs.get(key) or "").strip()
        if val and not val.startswith("data:"):
            return val
    return ""


def _raw_text(node: Node) -> str:
    parts = []
    for ch in node.children:
        if isinstance(ch, str):
            parts.append(ch)
        elif ch.tag == "br":
            parts.append("\n")
        elif ch.tag not in JUNK_TAGS:
            parts.append(_raw_text(ch))
    return "".join(parts)


def _table_md(node: Node) -> list[str]:
    rows = []
    for tr in node.find_all("tr"):
        cells = []
        for cell in tr.children:
            if isinstance(cell, Node) and cell.tag in ("td", "th"):
                txt = _collapse(" ".join(_inline_parts(cell, ""))).strip().replace("|", "\\|")
                cells.append(txt)
        if cells and any(c for c in cells):
            rows.append(cells)
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    md = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join([" --- "] * width) + "|"]
    for r in rows[1:]:
        md.append("| " + " | ".join(r) + " |")
    return md


def _list_md(node: Node, base: str, ordered: bool, depth: int = 0) -> list[str]:
    lines = []
    idx = 0
    for li in node.children:
        if not isinstance(li, Node) or li.tag != "li":
            continue
        idx += 1
        marker = f"{idx}. " if ordered else "- "
        own = []
        nested = []
        for ch in li.children:
            if isinstance(ch, Node) and ch.tag in ("ul", "ol"):
                nested.append(ch)
            else:
                own.append(_inline(ch, base) if isinstance(ch, Node) else _collapse(ch))
        text = _collapse(" ".join(own)).strip()
        pad = "  " * depth
        if text:
            lines.append(f"{pad}{marker}{text}")
        for sub in nested:
            lines.extend(_list_md(sub, base, sub.tag == "ol", depth + 1))
    return lines


def _blockquote_md(node: Node, base: str) -> list[str]:
    inner = [ln for ln in _render(node, base) if ln.strip()]
    return [("> " + ln) for ln in inner]


def _render(node: Node, base: str) -> list[str]:
    lines: list[str] = []
    buf: list[str] = []

    def flush():
        if buf:
            text = _collapse(" ".join(buf)).strip()
            if text:
                lines.append(text)
                lines.append("")
            buf.clear()

    for ch in node.children:
        if isinstance(ch, str):
            t = _collapse(ch)
            if t.strip():
                buf.append(t)
            continue
        tag = ch.tag
        if tag in JUNK_TAGS:
            continue
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            flush()
            txt = _collapse(_inline(ch, base)).strip()
            if txt:
                lines.extend([f"{'#' * int(tag[1])} {txt}", ""])
        elif tag == "p":
            flush()
            txt = _collapse(_inline(ch, base)).strip()
            if txt:
                lines.extend([txt, ""])
        elif tag == "br":
            buf.append(" ")
        elif tag == "hr":
            flush()
            lines.extend(["---", ""])
        elif tag in ("ul", "ol"):
            flush()
            items = _list_md(ch, base, tag == "ol")
            if items:
                lines.extend(items + [""])
        elif tag == "table":
            flush()
            tbl = _table_md(ch)
            if tbl:
                lines.extend(tbl + [""])
        elif tag == "blockquote":
            flush()
            quot = _blockquote_md(ch, base)
            if quot:
                lines.extend(quot + [""])
        elif tag == "pre":
            flush()
            code = _raw_text(ch).strip("\n")
            if code.strip():
                lines.extend(["```", code, "```", ""])
        elif tag == "img":
            src = _clean_img(ch)
            if src:
                buf.append(f"![]({_abs_url(src, base) or src})")
        elif tag in BLOCK_TAGS:
            flush()
            lines.extend(_render(ch, base))
        else:
            piece = _inline(ch, base).strip()
            if piece:
                buf.append(piece)
    flush()
    return lines


def _clean_markdown(lines: list[str]) -> str:
    text = "\n".join(lines)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # пустые заголовки и повисшие маркеры
    text = re.sub(r"^#{1,6}\s*$", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def _meta_of(root: Node) -> dict:
    meta = {}
    title_node = root.first("title")
    meta["title"] = _collapse(title_node.text()).strip() if title_node else ""
    html_node = root.first("html")
    if html_node is not None:
        meta["lang"] = (html_node.attrs.get("lang") or "").strip()
    desc = ""
    robots_meta = ""
    og_title = ""
    canonical = ""
    for n in root.find_all("meta"):
        name = (n.attrs.get("name") or n.attrs.get("property") or "").lower()
        content = (n.attrs.get("content") or "").strip()
        if name == "description" and not desc:
            desc = content
        elif name == "robots" and not robots_meta:
            robots_meta = content
        elif name in ("og:title", "twitter:title") and not og_title:
            og_title = content
    for n in root.find_all("link"):
        if (n.attrs.get("rel") or "").lower() == "canonical":
            canonical = (n.attrs.get("href") or "").strip()
            break
    meta["description"] = desc
    meta["canonical"] = canonical
    meta["meta_robots"] = robots_meta
    meta["og_title"] = og_title
    meta["h1_count"] = len([n for n in root.find_all("h1") if n.text().strip()])
    meta["h2_count"] = len([n for n in root.find_all("h2") if n.text().strip()])
    meta["img_count"] = len(root.find_all("img"))
    return meta


def html_to_markdown(html: str, base_url: str) -> tuple[str, dict]:
    """Вернуть (markdown, метаданные страницы)."""
    builder = TreeBuilder()
    try:
        builder.feed(html)
        builder.close()
    except Exception:  # кривой HTML — берём то, что успели разобрать
        pass
    root = builder.root
    meta = _meta_of(root)
    if not meta.get("title"):
        t = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        meta["title"] = _collapse(re.sub(r"<[^>]+>", "", t.group(1))).strip() if t else ""
    content = _pick_content_root(root)
    _prune(content)
    raw_lines = _render(content, base_url)
    md = _clean_markdown(raw_lines)

    # тонкий результат (JS-сайт, обрезка по разметке) — пробуем всю страницу
    if len(md.split()) < 80:
        body = root.first("body") or root
        if body is not content:
            _prune(body)
            alt = _clean_markdown(_render(body, base_url))
            if len(alt.split()) > len(md.split()):
                md = alt

    meta["words"] = len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", md))
    h1s = [n for n in root.find_all("h1") if n.text().strip()]
    meta["h1"] = _collapse(h1s[0].text()).strip() if h1s else ""
    return md, meta


# ------------------------------------------------------------- сеть

class _Robots:
    def __init__(self, text: str):
        self.rules: list[tuple[int, bool]] = []  # (длина, allow)
        agent = None
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            key = key.strip().lower()
            val = val.strip()
            if key == "user-agent":
                agent = val.lower()
            elif key in ("disallow", "allow") and agent in ("*", None):
                if not val:
                    continue
                self.rules.append((len(val), key == "allow", val))

    def allowed(self, path: str) -> bool:
        path = path or "/"
        best = None
        for length, allow, prefix in self.rules:
            if path.startswith(prefix):
                if best is None or length > best[0]:
                    best = (length, allow)
        return True if best is None else best[1]


def _opener(insecure: bool):
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener()


def _http_get(url: str, timeout: float, max_bytes: int, ua: str = USER_AGENT,
              insecure: bool = False):
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.6",
    })
    with _opener(insecure).open(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        headers = dict(resp.headers.items())
        body = resp.read(max_bytes + 1)
        final = resp.geturl()
    return status, headers, body, final


def _is_ssl_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}"
    return "CERTIFICATE_VERIFY_FAILED" in text or isinstance(exc, ssl.SSLError)


def _decode(body: bytes, headers: dict) -> tuple[str, str]:
    ctype = headers.get("Content-Type", "") or ""
    enc = ""
    m = re.search(r"charset=([\w\-]+)", ctype, re.I)
    if m:
        enc = m.group(1).lower()
    if not enc:
        head = body[:4096].decode("ascii", "ignore")
        m = re.search(r'charset=["\']?([\w\-]+)', head, re.I)
        if m:
            enc = m.group(1).lower()
    for candidate in [enc] if enc else []:
        try:
            return body.decode(candidate, "replace"), candidate
        except LookupError:
            pass
    try:
        return body.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return body.decode("cp1251", "replace"), "cp1251"


def _robots_allowed(url: str, timeout: float, ua: str = USER_AGENT) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        status, headers, body, _ = _http_get(robots_url, timeout, 262144, ua)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, f"robots.txt {e.code} — доступ закрыт"
        return True, "robots.txt нет — считаем разрешено"
    except Exception as e:  # нет сети/таймаут: не блокируем, но фиксируем
        return True, f"robots.txt не прочитан ({type(e).__name__})"
    text, _ = _decode(body, headers)
    rules = _Robots(text)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return rules.allowed(path), "robots.txt"


# ------------------------------------------------------------- шаг целиком

def _safe_name(domain: str) -> str:
    name = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._-]+", "_", domain).strip("._")
    return name or "domain"


def _front_matter(pairs: list[tuple[str, str]]) -> str:
    lines = ["---"]
    for key, val in pairs:
        val = str(val).replace("\n", " ").strip()
        lines.append(f'{key}: "{val}"')
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def _target_url(entry: dict) -> str:
    for key in ("best_url", "url"):
        val = (entry.get(key) or "").strip()
        if val:
            return val
    urls = entry.get("sample_urls") or []
    return (urls[0] if urls else "").strip()


def load_selection(path: Path) -> tuple[dict, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    meta = data.get("meta") or {}
    selected = data.get("selected") or data.get("candidates") or []
    return meta, selected


NUM_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\.?\s+")


def parse_pasted_list(text: str) -> list[dict]:
    """Разобрать список, скопированный из HTML выбора.

    Формат строк: «1. domain.by/path», «1.2 domain.by/blog/post»,
    «Список выбранных доменов:» — заголовок пропускается.
    """
    out: list[dict] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip().strip("\u00a0")
        if not line or line.lower().startswith("список выбранных"):
            continue
        line = NUM_PREFIX.sub("", line).strip().rstrip(",")
        if not line or line.startswith("#"):
            continue
        if "://" in line:
            url = line
        elif "/" in line:
            url = "https://" + line
        else:
            url = "https://" + line + "/"
        domain = url.split("://", 1)[1].split("/", 1)[0].lower().removeprefix("www.")
        marker = url.rstrip("/").lower()
        if marker in seen:
            continue
        seen.add(marker)
        out.append({"domain": domain, "url": url})
    return out


def page_name(domain: str, url: str) -> str:
    """Имя файла: домен + путь через дефис (домен без схемы и www)."""
    parsed = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    path = (parsed.path or "").strip("/")
    base = _safe_name(domain)
    if not path:
        return base
    slug = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._-]+", "-", path.replace("/", "-")).strip("-._")
    return f"{base}__{slug[:80]}" if slug else base


def run(args) -> int:
    out_dir = Path(args.out)
    pages_dir = Path(args.pages_dir) if args.pages_dir else out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_config(args.config, None)
    use_page_names = False
    list_src = getattr(args, "list", None)
    if list_src:
        # список, скопированный из HTML выбора: «1. domain.by/path», «1.2 domain.by/blog/post»
        text = sys.stdin.read() if list_src == "-" else Path(list_src).read_text(encoding="utf-8")
        entries = parse_pasted_list(text)
        if not entries:
            print("❌ В списке не нашлось ни одного домена.")
            return 2
        sel_path = Path(list_src) if list_src != "-" else Path("(stdin)")
        meta = {"is_demo": False, "from_list": str(sel_path), "counts": {"candidates": len(entries)}}
        selected = [{"domain": e["domain"], "best_url": e["url"], "url": e["url"]} for e in entries]
        use_page_names = True
        print(f"▶ Страницы конкурентов · список: {sel_path} · адресов: {len(selected)} · папка: {pages_dir}")
    else:
        sel_path = Path(args.selection)
        if not sel_path.exists():
            print(f"❌ Нет файла selection: {sel_path}")
            print("   Сначала: python3 -m serp_pipeline export --data out/competitors.json --select ... --out out")
            print("   Или передайте готовый список: --list selection-list.txt (- = stdin)")
            return 2
        meta, selected = load_selection(sel_path)
        print(f"▶ Страницы конкурентов · selection: {sel_path} · доменов: {len(selected)} "
              f"· папка: {pages_dir}")
        if meta.get("is_demo"):
            print("  ⚠️  selection собран на демо-данных — страницы будут демо-доменов.")
    only = set()
    if args.only:
        only = {d.strip().lower().removeprefix("www.") for d in args.only.split(",") if d.strip()}

    journal = []
    used_names: set[str] = set()
    ok = skipped = failed = 0

    for idx, entry in enumerate(selected, 1):
        domain = (entry.get("domain") or "").lower().strip()
        if not domain:
            continue
        if only and domain not in only:
            continue
        url = _target_url(entry)
        record = {
            "n": idx,
            "domain": domain,
            "url": url,
            "status": "",
            "reason": "",
            "html": "",
            "md": "",
            "bytes": 0,
            "words": 0,
            "encoding": "",
            "http_status": 0,
            "final_url": "",
        }

        # 1. blocklist: Яндекс, 103.by, соцсети, Redsale и прочие посредники
        verdict = blocklist_mod.classify(url or f"https://{domain}/", cfg.blocklist)
        if verdict:
            record["status"] = "skipped"
            record["reason"] = f"blocklist: {verdict[1]}"
            journal.append(record)
            skipped += 1
            print(f"  ⏭  {domain} — пропущен ({verdict[1]})")
            continue

        if not url:
            record["status"] = "failed"
            record["reason"] = "нет URL страницы в selection"
            journal.append(record)
            failed += 1
            print(f"  ✗  {domain} — нет URL в selection")
            continue

        # 2. robots.txt
        if not args.ignore_robots:
            allowed, why = _robots_allowed(url, args.timeout)
            if not allowed:
                record["status"] = "skipped"
                record["reason"] = f"robots.txt запрещает ({why})"
                journal.append(record)
                skipped += 1
                print(f"  ⏭  {domain} — пропущен: robots.txt запрещает загрузку")
                continue

        # 3. скачивание с ретраями (при ошибке TLS — повтор без проверки сертификата)
        body = headers = None
        status_code = 0
        final_url = url
        last_err = ""
        tls_note = "verified"
        for attempt in range(1, args.retries + 1):
            try:
                status_code, headers, body, final_url = _http_get(url, args.timeout, args.max_bytes)
                last_err = ""
                break
            except urllib.error.HTTPError as e:
                last_err = f"HTTP {e.code}"
                status_code = e.code
                if e.code in (403, 404, 410, 429, 500, 503):
                    time.sleep(args.delay * attempt)
                    continue
                break
            except Exception as e:
                if _is_ssl_error(e) and not args.strict_tls:
                    try:
                        status_code, headers, body, final_url = _http_get(
                            url, args.timeout, args.max_bytes, insecure=True)
                        last_err = ""
                        tls_note = "unverified (сертификат сайта не прошёл проверку)"
                        break
                    except Exception as e2:
                        last_err = f"{type(e2).__name__}: {e2}"
                else:
                    last_err = f"{type(e).__name__}: {e}"
                time.sleep(args.delay * attempt)
        if body is None:
            record["status"] = "failed"
            record["reason"] = last_err or "нет ответа"
            record["http_status"] = status_code
            journal.append(record)
            failed += 1
            print(f"  ✗  {domain} — не скачано: {record['reason']}")
            continue
        if len(body) > args.max_bytes:
            body = body[: args.max_bytes]

        html, encoding = _decode(body, headers or {})
        md, page_meta = html_to_markdown(html, final_url or url)

        base_name = page_name(domain, url) if use_page_names else _safe_name(domain)
        name = base_name
        n = 2
        while name in used_names:          # один домен дважды — domain.com-2
            name = f"{base_name}-{n}"
            n += 1
        used_names.add(name)

        html_path = pages_dir / f"{name}.html"
        md_path = pages_dir / f"{name}.md"
        html_path.write_bytes(body)

        fm = _front_matter([
            ("domain", domain),
            ("url", url),
            ("final_url", final_url or url),
            ("http_status", status_code),
            ("fetched_at", time.strftime("%Y-%m-%d %H:%M %Z")),
            ("encoding", encoding),
            ("tls", tls_note),
            ("bytes", len(body)),
            ("sha256", hashlib.sha256(body).hexdigest()),
            ("title", page_meta.get("title", "")),
            ("h1", page_meta.get("h1", "")),
            ("description", page_meta.get("description", "")),
            ("canonical", page_meta.get("canonical", "")),
            ("meta_robots", page_meta.get("meta_robots", "")),
            ("lang", page_meta.get("lang", "")),
            ("headings", f"h1={page_meta.get('h1_count', 0)}, h2={page_meta.get('h2_count', 0)}"),
            ("images", page_meta.get("img_count", 0)),
            ("words", page_meta.get("words", 0)),
            ("source_html", html_path.name),
        ])
        md_path.write_text(fm + md, encoding="utf-8")

        record.update({
            "status": "ok",
            "html": str(html_path),
            "md": str(md_path),
            "bytes": len(body),
            "words": page_meta.get("words", 0),
            "encoding": encoding,
            "http_status": status_code,
            "final_url": final_url or url,
        })
        journal.append(record)
        ok += 1
        print(f"  ✓  {domain} — {len(body) // 1024} КБ HTML, {page_meta.get('words', 0)} слов "
              f"→ {name}.md")

        if idx < len(selected):
            time.sleep(args.delay)

    index = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "selection": str(sel_path),
        "pages_dir": str(pages_dir),
        "summary": {"ok": ok, "skipped": skipped, "failed": failed},
        "pages": journal,
    }
    (pages_dir / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # лёгкая сводка в тему (уходит в git вместо самих страниц)
    from . import journal
    summary = journal.pages_summary(index)
    (out_dir / journal.PAGES_SUMMARY).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    journal.update_run(out_dir, pages={
        "ok": summary["ok"], "failed": summary["failed"], "skipped": summary["skipped"],
        "words": summary["words"], "dir": summary["dir"],
    })
    journal.build_index(out_dir)

    print(f"\n  итог: скачано {ok} · пропущено {skipped} · ошибок {failed}")
    print(f"  папка: {pages_dir}  (index.json — журнал)")
    return 0 if ok else 1
