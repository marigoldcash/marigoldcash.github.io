#!/usr/bin/env python3
"""The site in eight languages.

Every page except the whitepaper exists in English, Spanish, German, French,
Italian, Portuguese, Russian and Chinese. English is the only one anybody
edits; the others are written by this tool.

    marigold.cash/faq/        the English page, edited by hand
    i18n/faq/es.json          its Spanish, one entry per piece of text
    marigold.cash/es/faq/     written by this tool from the two

Each entry in a translation file keeps the English it was translated from.
That is the point of the format: when an English page changes, `refresh`
finds exactly which entries no longer match, marks them stale, and keeps the
old translation beside the new English so a translator can see what moved.
A stale entry is still used (an outdated sentence beats a hole in the page);
a missing one falls back to English. Both are reported, and `--check` fails on
either.

Three kinds of page:

  routed    a page at its own address in each language: /faq/, /es/faq/ ...
            Written in full to /<lang>/... by `build`.
  external  routed pages written somewhere else and copied in: the litepaper,
            whose eight files come from whitepaper/ in the marigold repository.
            This tool only gives them their alternate-language links.
  inline    a page that has to stay at one address, because Telegram or
            another host opens it by a fixed URL: the Mini App and its
            scanner. All eight languages ride in the page and a few lines of
            script choose one — from ?lang=, Telegram's language, an earlier
            choice on this site, or the browser.

Messages a page's script shows are kept in a JSON block,
<script type="application/json" id="page-strings">, which the script reads;
its values are translated like any other text.

Usage:
    python3 tools/i18n.py refresh     after editing English: update every translation file
    python3 tools/i18n.py status      what is missing, stale or broken, per page and language
    python3 tools/i18n.py build       write the translated pages (tools/chrome.py runs this)
    python3 tools/i18n.py build --check
"""
from __future__ import annotations

import html
import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "i18n"
SITE = "https://marigold.cash"

LANGS = ["es", "de", "fr", "it", "pt", "ru", "zh"]
ALL = ["en"] + LANGS
HREFLANG = {"zh": "zh-Hans"}
OG_LOCALE = {"en": "en_GB", "es": "es_ES", "de": "de_DE", "fr": "fr_FR", "it": "it_IT",
             "pt": "pt_BR", "ru": "ru_RU", "zh": "zh_CN"}

ROUTED = {
    "home": "index.html",
    "faq": "faq/index.html",
    "companies": "companies/index.html",
    "about": "about/index.html",
}
EXTERNAL = {"litepaper": "litepaper/index.html"}
INLINE = {"app": "app/index.html", "scan": "app/scan/index.html"}

# Paths that exist in every language, so a link to one of them from a
# translated page goes to the same language. The whitepaper is English only
# and keeps its one address.
LOCAL_PATHS = ("/", "/faq/", "/companies/", "/about/", "/litepaper/")


def url_of(rel: str, lang: str = "en") -> str:
    path = "/" + rel[: -len("index.html")]
    return path if lang == "en" else f"/{lang}{path}"


def html_lang(lang: str) -> str:
    return HREFLANG.get(lang, lang)


# --------------------------------------------------------------------------
# a parse that keeps positions
# --------------------------------------------------------------------------

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr"}


class Node:
    def __init__(self, tag="", attrs=(), s0=0, s1=0, parent=None):
        self.tag, self.attrs = tag, dict(attrs)
        self.s0, self.s1 = s0, s1          # the start tag
        self.e0 = self.e1 = s1             # the end tag (empty for void elements)
        self.parent, self.children = parent, []

    def walk(self):
        for c in self.children:
            yield c
            yield from c.walk()


class Tree(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.lines = [0] + [m.end() for m in re.finditer("\n", text)]
        self.root = Node()
        self.root.e0 = self.root.e1 = len(text)
        self.stack = [self.root]
        self.feed(text)
        self.close()

    def _off(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def _open(self, tag, attrs, push):
        s0 = self._off()
        s1 = s0 + len(self.get_starttag_text())
        n = Node(tag, attrs, s0, s1, self.stack[-1])
        self.stack[-1].children.append(n)
        if push and tag not in VOID:
            self.stack.append(n)

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, True)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, False)

    def handle_endtag(self, tag):
        e0 = self._off()
        e1 = self.text.index(">", e0) + 1
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                for j in range(len(self.stack) - 1, i, -1):   # implicitly closed
                    self.stack[j].e0 = self.stack[j].e1 = e0
                self.stack[i].e0, self.stack[i].e1 = e0, e1
                del self.stack[i:]
                return


# --------------------------------------------------------------------------
# what is text
# --------------------------------------------------------------------------

# Elements that can be one piece of text, if nothing block-like is inside them.
CANDIDATES = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "summary", "dt", "dd", "td", "th",
              "caption", "figcaption", "option", "button", "label", "blockquote", "div", "text",
              "a", "span", "strong", "em", "b", "small"}
# Elements that make their container more than one piece of text.
BLOCKS = {"p", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "main",
          "article", "aside", "header", "footer", "nav", "details", "summary", "dl", "dt", "dd",
          "table", "thead", "tbody", "tfoot", "tr", "td", "th", "figure", "figcaption", "form",
          "select", "option", "pre", "svg", "g", "text", "blockquote", "textarea", "button",
          "label", "caption"}
# Never text to translate: code, commands, scripts.
SKIP = {"script", "style", "pre", "code", "template", "noscript", "head"}
ATTRS = ("aria-label", "alt", "title", "placeholder")
META = {("name", "description"), ("property", "og:title"), ("property", "og:description"),
        ("property", "og:image:alt"), ("name", "twitter:title"), ("name", "twitter:description")}

LETTER = re.compile(r"[^\W\d_]", re.U)


def letters_outside_code(inner: str) -> bool:
    s = re.sub(r"<code\b.*?</code>", " ", inner, flags=re.S)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return bool(LETTER.search(s))


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class Item:
    """One piece of translatable text, and where it sits in the page."""

    def __init__(self, kind, where, en, span, node=None, attr=None):
        self.kind, self.where, self.en, self.span = kind, where, en, span
        self.node, self.attr = node, attr


def describe(node: Node) -> str:
    """A short pointer for a translator: the tag, its class, the section it is in."""
    d = node.tag + ("." + node.attrs["class"].split()[0] if node.attrs.get("class") else "")
    p = node.parent
    while p is not None and p.tag:
        if p.attrs.get("id"):
            return f"{d} in #{p.attrs['id']}"
        p = p.parent
    return d


def attr_span(text: str, node: Node, name: str):
    raw = text[node.s0 : node.s1]
    m = re.search(rf'\s{re.escape(name)}\s*=\s*("([^"]*)"|\'([^\']*)\')', raw)
    if not m:
        return None
    g = 2 if m.group(2) is not None else 3
    return node.s0 + m.start(g), node.s0 + m.end(g)


def region_bounds(text: str):
    """The part of the body a page owns: everything between the shared header and footer."""
    a = text.find("<!-- /chrome:header -->")
    b = text.find("<!-- chrome:footer -->")
    if a >= 0 and b >= 0:
        return a, b
    m = re.search(r"<body[^>]*>", text)
    if m:
        return m.end(), len(text)
    # HTML lets a page leave out <head> and <body>; its own content then
    # starts after the head, or failing that at <main>
    head = text.find("</head>")
    if head >= 0:
        return head + len("</head>"), len(text)
    main = text.find("<main")
    return (main if main >= 0 else 0), len(text)


def extract(text: str):
    """Every piece of text on an English page, in document order."""
    tree = Tree(text)
    lo, hi = region_bounds(text)
    items: list[Item] = []
    warnings: list[str] = []

    # <title> and the link-preview text
    for n in tree.root.walk():
        if n.tag == "title" and n.s0 < lo:
            items.append(Item("meta:title", "<title>", text[n.s1 : n.e0], (n.s1, n.e0), n))
        if n.tag == "meta" and n.s0 < lo:
            for k in ("name", "property"):
                if (k, n.attrs.get(k)) in META:
                    sp = attr_span(text, n, "content")
                    if sp:
                        items.append(Item(f"meta:{n.attrs[k]}", f"meta {n.attrs[k]}",
                                          html.unescape(text[sp[0]:sp[1]]), sp, n, "content"))

    def visit(node: Node, inside_item=False):
        for c in node.children:
            if not (lo <= c.s0 < hi):
                if c.s0 < hi:
                    visit(c, inside_item)
                continue
            if c.tag in SKIP or c.attrs.get("translate") == "no":
                continue
            if not inside_item:
                for a in ATTRS:
                    v = c.attrs.get(a)
                    if v and LETTER.search(v):
                        sp = attr_span(text, c, a)
                        if sp:
                            items.append(Item(f"attr:{a}", f"{a} on {describe(c)}",
                                              html.unescape(text[sp[0]:sp[1]]), sp, c, a))
            if c.tag == "text" and "monospace" in c.attrs.get("font-family", ""):
                continue   # a command drawn in a screenshot stays a command
            inner = text[c.s1 : c.e0]
            if (not inside_item and c.tag in CANDIDATES
                    and not any(d.tag in BLOCKS for d in c.walk())
                    and letters_outside_code(inner)):
                items.append(Item("block", describe(c), inner, (c.s1, c.e0), c))
                visit(c, True)    # attributes inside it travel with its markup
                continue
            if not inside_item:
                # text sitting loose beside block children cannot be placed
                loose = inner
                for k in c.children:
                    loose = loose.replace(text[k.s0 : k.e1], " ")
                if c.tag not in SKIP and letters_outside_code(loose) and c.tag not in ("svg", "g", "select"):
                    warnings.append(f"loose text in {describe(c)}: {norm(html.unescape(re.sub(r'<[^>]+>', ' ', loose)))[:60]}")
            visit(c, inside_item)

    visit(tree.root)

    # messages the page's script shows
    for n in tree.root.walk():
        if n.tag == "script" and n.attrs.get("id") == "page-strings":
            body = text[n.s1 : n.e0]
            for k, v in json.loads(body).items():
                items.append(Item(f"string:{k}", f"script message {k}", v, (n.s1, n.e0), n))

    items.sort(key=lambda it: (it.kind.startswith("string:"), it.span[0]))
    return tree, items, warnings


# --------------------------------------------------------------------------
# translation files
# --------------------------------------------------------------------------

def tfile(key: str, lang: str) -> Path:
    return I18N / key / f"{lang}.json"


def load(key: str, lang: str) -> list[dict]:
    p = tfile(key, lang)
    return json.loads(p.read_text())["items"] if p.exists() else []


def merge(items: list[Item], stored: list[dict]) -> list[dict]:
    """Line the stored translations up with the page as it is now.

    Unchanged English keeps its translation. English that changed in place is
    found by position between two unchanged neighbours, kept, and marked
    stale with the English it was made from. New English has no translation."""
    cur = [(it.kind, norm(it.en)) for it in items]
    old = [(d["kind"], norm(d["en"])) for d in stored]
    at, used, cursor = {}, set(), 0
    for i, k in enumerate(cur):
        hit = next((j for j in range(cursor, len(old)) if old[j] == k and j not in used), None)
        if hit is None:
            hit = next((j for j in range(len(old)) if old[j] == k and j not in used), None)
        if hit is not None:
            at[i] = hit
            used.add(hit)
            cursor = hit + 1
    anchors = sorted(at)
    for left, right in zip([None] + anchors, anchors + [None]):
        lo_i = 0 if left is None else left + 1
        hi_i = len(cur) if right is None else right
        lo_j = 0 if left is None else at[left] + 1
        hi_j = len(old) if right is None else at[right]
        gi = [i for i in range(lo_i, hi_i) if i not in at]
        gj = [j for j in range(lo_j, hi_j) if j not in used]
        if gi and len(gi) == len(gj) and all(cur[i][0] == old[j][0] for i, j in zip(gi, gj)):
            for i, j in zip(gi, gj):
                at[i] = j
                used.add(j)

    out = []
    for i, it in enumerate(items):
        entry = {"id": i + 1, "kind": it.kind, "where": it.where, "en": norm(it.en), "t": None}
        j = at.get(i)
        if j is not None:
            d = stored[j]
            entry["t"] = d.get("t")
            if norm(d["en"]) != norm(it.en):
                entry["stale"] = True
                entry["was"] = d.get("was", d["en"]) if d.get("stale") else d["en"]
            elif d.get("stale"):
                entry["stale"], entry["was"] = True, d.get("was")
        out.append(entry)
    return out


def save(key: str, lang: str, entries: list[dict]):
    p = tfile(key, lang)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"page": key, "lang": lang, "items": entries}, ensure_ascii=False, indent=1) + "\n")


# --------------------------------------------------------------------------
# checking a translation against its English
# --------------------------------------------------------------------------

def markup(s: str):
    tags = Counter()
    for m in re.finditer(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>", s):
        close, tag, rest = m.groups()
        href = re.search(r'href="([^"]*)"', rest)
        tags[(close, tag.lower(), href.group(1) if href else "")] += 1
    codes = Counter(re.findall(r"<code\b[^>]*>(.*?)</code>", s, re.S))
    return tags, codes


def problems(entry: dict) -> list[str]:
    t, en, kind = entry.get("t"), entry["en"], entry["kind"]
    if not t:
        return []
    out = []
    if kind == "block":
        te, ce = markup(en)
        tt, ct = markup(t)
        if te != tt:
            out.append("markup differs from the English: " + ", ".join(
                f"{'</' if c else '<'}{g}{' ' + h if h else ''}> {te[(c, g, h)]}→{tt[(c, g, h)]}"
                for (c, g, h) in set(te) | set(tt) if te[(c, g, h)] != tt[(c, g, h)]))
        if ce != ct:
            out.append("code changed: " + ", ".join(sorted(set(ce) ^ set(ct)))[:120])
    else:
        if "<" in t and "<" not in en:
            out.append("markup in plain text")
    ph_en, ph_t = set(re.findall(r"\{[a-z_]+\}", en)), set(re.findall(r"\{[a-z_]+\}", t))
    if ph_en != ph_t:
        out.append(f"placeholders {sorted(ph_en)} → {sorted(ph_t)}")
    return out



# --------------------------------------------------------------------------
# the shared header and footer
# --------------------------------------------------------------------------

# Every word of the chrome that tools/chrome.py stamps on a page, with a note
# for the translator. Keys are what chrome.py asks for. The whitepaper's own
# face is not here: that page is English only.
CHROME_EN = {
    "tab_take": ("Take a note", "first tab on the front page, gold: jumps to the three steps that get you started"),
    "tab_home": ("Home", "first tab on every other page"),
    "tab_litepaper": ("Litepaper", "tab: the short paper"),
    "tab_whitepaper": ("Whitepaper", "tab: the full technical paper, which exists ONLY IN ENGLISH — in other languages say so briefly, e.g. 'Whitepaper (EN)'"),
    "tab_faq": ("Questions", "tab: the questions-and-answers page"),
    "tab_companies": ("Companies", "tab: the page for businesses"),
    "tab_about": ("About", "tab: who we are"),
    "pages_label": ("Pages", "screen-reader label for the row of tabs"),
    "note_label": ("Marigold specimen note", "screen-reader label for the header, which is drawn as a banknote"),
    "flower_alt": ("Marigold flower", "description of the flower picture"),
    "specimen": ("specimen", "printed on the banknote header as 'Nº 000004 — specimen', like a sample banknote"),
    "to_top": ("Back to the top", "label of the round button that scrolls back up"),
    "theme_label": ("Switch between day and night", "screen-reader label of the sun/moon button"),
    "lang_label": ("Language", "screen-reader label of the language picker"),
    "footer1": ("No token sale. No presale. Nothing to buy yet.", "footer line"),
    "footer2": ("When there is something real, it will be here.", "footer line"),
    "home_tagline": ('Digital cash in fixed notes of <strong>1, 10, 100</strong> and <strong>1,000</strong>.<br>Notes you hold, hand over, and understand.',
                     "the front page's line on the banknote header, under the name"),
    "home_status": ("Public testnet · open", "small gold line on the front page's banknote, a link to the three steps"),
    "litepaper_status": ("Litepaper · eight languages", "small gold line on the litepaper's banknote header"),
    "faq_title": ("Questions", "the questions page's title on its banknote header"),
    "faq_tag": ("short answers, with the trade-offs stated rather than smoothed over", "the line under that title, lowercase in English"),
    "faq_status": ("Questions · and straight answers", "small gold line on the same header"),
    "companies_title": ("For companies", "the companies page's title on its banknote header"),
    "companies_tag": ("prove your records were there: a lane of your own on the chain", "the line under that title, lowercase in English"),
    "companies_status": ("For companies · anchoring", "small gold line on the same header"),
    "about_title": ("About", "the about page's title on its banknote header"),
    "about_tag": ("who we are, and the company behind Marigold", "the line under that title, lowercase in English"),
    "about_status": ("About · marigold.cash", "small gold line on the same header"),
    "faucet_title": ("The faucet", "the faucet page's title on its banknote header"),
    "faucet_tag": ("three real notes an hour, for the testnet", "the line under that title, lowercase in English"),
    "faucet_status": ("Testnet faucet · 11.10 MAGLD a claim", "small gold line on the same header"),
}


def chrome_items() -> list[Item]:
    out = []
    for key, (en, note) in CHROME_EN.items():
        kind = "block" if "<" in en else "chrome"
        out.append(Item(kind, f"{key}: {note}", en, (0, 0)))
    return out


def chrome_strings(lang: str) -> dict:
    """The chrome in one language: a translation where there is a sound one,
    English where there is not."""
    items = chrome_items()
    keys = list(CHROME_EN)
    if lang == "en":
        return {k: CHROME_EN[k][0] for k in keys}
    out = {}
    for k, it, e in zip(keys, items, merge(items, load("chrome", lang))):
        out[k] = e["t"] if e.get("t") and not problems(e) else CHROME_EN[k][0]
    return out

# --------------------------------------------------------------------------
# writing pages
# --------------------------------------------------------------------------

def render(entry_t: str, item: Item) -> str:
    if item.kind == "block" or item.kind == "meta:title":
        return entry_t if item.kind == "block" else html.escape(entry_t, quote=False)
    return html.escape(entry_t, quote=True)


def substitute(text: str, items: list[Item], entries: list[dict], report: Counter, issues: list):
    reps, strings = [], {}
    strings_span = None
    for it, e in zip(items, entries):
        t = e.get("t")
        if not t:
            report["missing"] += 1
            if it.kind.startswith("string:"):
                strings[it.kind[7:]] = it.en
                strings_span = it.span
            continue
        bad = problems(e)
        if bad:
            report["broken"] += 1
            issues.append((e["id"], it.where, bad))
            if it.kind.startswith("string:"):
                strings[it.kind[7:]] = it.en
                strings_span = it.span
            continue
        if e.get("stale"):
            report["stale"] += 1
        report["done"] += 1
        if it.kind.startswith("string:"):
            strings[it.kind[7:]] = t
            strings_span = it.span
        else:
            reps.append((it.span, render(t, it)))
    if strings_span:
        reps.append((strings_span, json.dumps(strings, ensure_ascii=False)))
    for (a, b), new in sorted(reps, key=lambda r: -r[0][0]):
        text = text[:a] + new + text[b:]
    return text


def localize_links(text: str, lang: str) -> str:
    """Links to pages that exist in every language follow the reader's language."""
    def fix(m):
        href = m.group(1)
        path, _, frag = href.partition("#")
        if path in LOCAL_PATHS:
            return f'href="/{lang}{path}{"#" + frag if frag else ""}"'
        if href.startswith("https://faucet.marigold.cash") and "lang=" not in href:
            base = href.rstrip("/")
            return f'href="{base}/?lang={lang}"'
        return m.group(0)
    return re.sub(r'href="([^"]*)"', fix, text)


def alternates(rel: str, lang: str) -> str:
    lines = ["<!-- i18n:alternates -->",
             f'<link rel="canonical" href="{SITE}{url_of(rel, lang)}">']
    for l in ALL:
        lines.append(f'<link rel="alternate" hreflang="{html_lang(l)}" href="{SITE}{url_of(rel, l)}">')
    lines.append(f'<link rel="alternate" hreflang="x-default" href="{SITE}{url_of(rel)}">')
    lines.append(f'<meta property="og:locale" content="{OG_LOCALE[lang]}">')
    lines.append("<!-- /i18n:alternates -->")
    return "\n".join(lines)


def with_alternates(text: str, rel: str, lang: str) -> str:
    block = alternates(rel, lang)
    a, b = text.find("<!-- i18n:alternates -->"), text.find("<!-- /i18n:alternates -->")
    if a >= 0 and b >= 0:
        return text[:a] + block + text[b + len("<!-- /i18n:alternates -->"):]
    i = text.find("</head>")
    return text[:i] + block + "\n" + text[i:]


def set_lang(text: str, lang: str) -> str:
    return re.sub(r'<html lang="[^"]*"', f'<html lang="{html_lang(lang)}"', text, count=1)


def set_og_url(text: str, rel: str, lang: str) -> str:
    return re.sub(r'(<meta property="og:url" content=")[^"]*(")', rf'\g<1>{SITE}{url_of(rel, lang)}\g<2>', text, count=1)


def keep_chrome(new: str, old: str) -> str:
    for name in ("header", "footer"):
        a, b = f"<!-- chrome:{name} -->", f"<!-- /chrome:{name} -->"
        oa, ob = old.find(a), old.find(b)
        na, nb = new.find(a), new.find(b)
        if min(oa, ob, na, nb) >= 0:
            new = new[:na] + old[oa:ob] + new[nb:]
    return new


def build_routed(key: str, rel: str, write: bool, totals: dict) -> int:
    src = ROOT / rel
    text = src.read_text()
    changed = 0
    english = set_og_url(with_alternates(text, rel, "en"), rel, "en")
    if english != text:
        changed += 1
        if write:
            src.write_text(english)
    # positions are taken from the page as it now is, language links included
    _, items, warnings = extract(english)
    for w in warnings:
        print(f"  WARNING  {rel}: {w}")
    for lang in LANGS:
        entries = merge(items, load(key, lang))
        report, issues = Counter(), []
        out = substitute(english, items, entries, report, issues)
        out = set_og_url(with_alternates(set_lang(out, lang), rel, lang), rel, lang)
        head_end = out.find("</head>")
        out = out[:head_end] + localize_links(out[head_end:], lang)
        dest = ROOT / lang / rel
        if dest.exists():
            # keep the header and footer this page already wears: they are
            # stamped in its language by tools/chrome.py, and a build on its
            # own must not leave the English ones in their place
            out = keep_chrome(out, dest.read_text())
        if not dest.exists() or dest.read_text() != out:
            changed += 1
            if write:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(out)
        totals[(key, lang)] = (report, len(items), issues)
    return changed


def build_external(key: str, rel: str, write: bool) -> int:
    changed = 0
    for lang in ALL:
        p = ROOT / (rel if lang == "en" else f"{lang}/{rel}")
        if not p.exists():
            print(f"  MISSING  {p.relative_to(ROOT)} — copy it from the marigold repository")
            continue
        text = p.read_text()
        new = set_og_url(with_alternates(text, rel, lang), rel, lang)
        if new != text:
            changed += 1
            if write:
                p.write_text(new)
    return changed


INLINE_RUNTIME = """<script>
  /* One address, eight languages: pick one before the page's own script runs.
     ?lang= first, then the language Telegram reports, then a choice made
     earlier on this site, then the browser. */
  (function () {
    var LANGS = %s, table = {};
    try { table = JSON.parse(document.getElementById("i18n-table").textContent); } catch (e) {}
    var pick = function (code) { code = String(code || "").toLowerCase().split(/[-_]/)[0]; return LANGS.indexOf(code) >= 0 ? code : null; };
    var lang = null;
    try { lang = pick(new URLSearchParams(location.search).get("lang")); } catch (e) {}
    if (!lang) { try { lang = pick(window.Telegram.WebApp.initDataUnsafe.user.language_code); } catch (e) {} }
    if (!lang) { try { lang = pick(localStorage.getItem("marigold-lang")); } catch (e) {} }
    if (!lang) { var w = navigator.languages || [navigator.language]; for (var i = 0; i < w.length && !lang; i++) lang = pick(w[i]); }
    lang = lang || "en";
    document.documentElement.lang = lang === "zh" ? "zh-Hans" : lang;
    var t = table[lang];
    if (!t) { var sel0 = document.getElementById("langSel"); if (sel0) sel0.value = "en"; return; }
    if (t.title) document.title = t.title;
    Array.prototype.forEach.call(document.querySelectorAll("[data-i18n]"), function (el) {
      var v = t[el.getAttribute("data-i18n")]; if (v) el.innerHTML = v;
    });
    ["placeholder", "aria-label", "alt", "title"].forEach(function (a) {
      Array.prototype.forEach.call(document.querySelectorAll("[data-i18n-" + a + "]"), function (el) {
        var v = t[el.getAttribute("data-i18n-" + a)]; if (v) el.setAttribute(a, v);
      });
    });
    // a page wearing the site's chrome (the faucet): its words, its picker,
    // and its links to the site follow the chosen language too
    Array.prototype.forEach.call(document.querySelectorAll("[data-i18n-chrome]"), function (el) {
      var v = t["c:" + el.getAttribute("data-i18n-chrome")]; if (v) el.innerHTML = v;
    });
    var sel = document.getElementById("langSel"); if (sel) sel.value = lang;
    var LOCAL = %s;
    Array.prototype.forEach.call(document.querySelectorAll('a[href^="https://marigold.cash/"]'), function (a) {
      var u = new URL(a.href);
      if (LOCAL.indexOf(u.pathname) >= 0) { u.pathname = "/" + lang + u.pathname; a.href = u.href; }
    });
    var s = document.getElementById("page-strings");
    if (s) {
      var en = {}; try { en = JSON.parse(s.textContent); } catch (e) {}
      Object.keys(en).forEach(function (k) { if (t["s:" + k]) en[k] = t["s:" + k]; });
      s.textContent = JSON.stringify(en);
    }
  })();
</script>"""


def build_inline(key: str, rel: str, write: bool, totals: dict, path: Path | None = None) -> int:
    src = path or ROOT / rel
    text = src.read_text()
    tree, items, warnings = extract(text)
    for w in warnings:
        print(f"  WARNING  {rel}: {w}")
    # mark every piece of text so the script can find it; numbers follow the page
    marks = []
    for i, it in enumerate(items, 1):
        if it.kind == "block":
            marks.append((it.node, "data-i18n", str(i)))
        elif it.kind.startswith("attr:"):
            marks.append((it.node, f"data-i18n-{it.attr}", str(i)))
    reps = []
    for node, name, val in marks:
        raw = text[node.s0 : node.s1]
        if re.search(rf'\s{name}="[^"]*"', raw):
            new = re.sub(rf'(\s{name}=")[^"]*(")', rf"\g<1>{val}\g<2>", raw)
        else:
            new = re.sub(r"(/?>)$", f' {name}="{val}"\\1', raw)
        reps.append(((node.s0, node.s1), new))
    table = {}
    for lang in LANGS:
        entries = merge(items, load(key, lang))
        report, issues, t = Counter(), [], {}
        for i, (it, e) in enumerate(zip(items, entries), 1):
            if not e.get("t"):
                report["missing"] += 1
                continue
            if problems(e):
                report["broken"] += 1
                issues.append((e["id"], it.where, problems(e)))
                continue
            report["done"] += 1
            if e.get("stale"):
                report["stale"] += 1
            if it.kind == "meta:title":
                t["title"] = e["t"]
            elif it.kind.startswith("string:"):
                t["s:" + it.kind[7:]] = e["t"]
            elif it.kind == "block" or it.kind.startswith("attr:"):
                t[str(i)] = e["t"]
        if "<!-- chrome:header -->" in text:
            for k, v in chrome_strings(lang).items():
                t["c:" + k] = v
        table[lang] = t
        totals[(key, lang)] = (report, len(items), issues)
    for (a, b), new in sorted(reps, key=lambda r: -r[0][0]):
        text = text[:a] + new + text[b:]
    block = ("<!-- i18n:inline -->\n"
             f'<script type="application/json" id="i18n-table">{json.dumps(table, ensure_ascii=False)}</script>\n'
             + INLINE_RUNTIME % (json.dumps(ALL), json.dumps(list(LOCAL_PATHS))) + "\n<!-- /i18n:inline -->")
    a, b = text.find("<!-- i18n:inline -->"), text.find("<!-- /i18n:inline -->")
    if a < 0 or b < 0:
        sys.exit(f"{rel}: the i18n:inline markers are missing — put them before the page's own script")
    text = text[:a] + block + text[b + len("<!-- /i18n:inline -->"):]
    if text != src.read_text():
        if write:
            src.write_text(text)
        return 1
    return 0


def sitemap() -> str:
    pages = [("index.html", "weekly", "1.0"), ("litepaper/index.html", "monthly", "0.8"),
             ("faq/index.html", "monthly", "0.6"), ("companies/index.html", "monthly", "0.6"),
             ("about/index.html", "monthly", "0.6")]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">']
    for rel, freq, prio in pages:
        for lang in ALL:
            out.append(f"  <url><loc>{SITE}{url_of(rel, lang)}</loc><changefreq>{freq}</changefreq><priority>{prio}</priority>")
            for l in ALL:
                out.append(f'    <xhtml:link rel="alternate" hreflang="{html_lang(l)}" href="{SITE}{url_of(rel, l)}"/>')
            out.append(f'    <xhtml:link rel="alternate" hreflang="x-default" href="{SITE}{url_of(rel)}"/>')
            out.append("  </url>")
    for loc, freq, prio in [("/whitepaper/", "monthly", "0.8"),
                            ("/litepaper/marigold-litepaper.pdf", "monthly", "0.5"),
                            ("/whitepaper/marigold-whitepaper.pdf", "monthly", "0.5")]:
        out.append(f"  <url><loc>{SITE}{loc}</loc><changefreq>{freq}</changefreq><priority>{prio}</priority></url>")
    out.append("</urlset>")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------

def every_page(extra=None):
    for key, rel in ROUTED.items():
        yield key, rel, "routed", None
    for key, rel in INLINE.items():
        yield key, rel, "inline", None
    for key, path in (extra or {}).items():
        yield key, key, "inline", Path(path)


def refresh(extra=None) -> int:
    for key, rel, mode, path in every_page(extra):
        text = (path or ROOT / rel).read_text()
        _, items, warnings = extract(text)
        for w in warnings:
            print(f"  WARNING  {rel}: {w}")
        for lang in LANGS:
            entries = merge(items, load(key, lang))
            save(key, lang, entries)
        stale = sum(1 for e in merge(items, load(key, LANGS[0])) if e.get("stale"))
        print(f"{key:10} {len(items):4d} pieces of text" + (f", {stale} changed since translated" if stale else ""))
    items = chrome_items()
    for lang in LANGS:
        save("chrome", lang, merge(items, load("chrome", lang)))
    print(f"{'chrome':10} {len(items):4d} pieces of text (the shared header and footer)")
    return 0


def build(write=True, extra=None, quiet=False) -> tuple[int, int]:
    totals: dict = {}
    changed = 0
    for key, rel, mode, path in every_page(extra):
        if mode == "routed":
            changed += build_routed(key, rel, write, totals)
        else:
            changed += build_inline(key, rel, write, totals, path)
    for key, rel in EXTERNAL.items():
        changed += build_external(key, rel, write)
    sm = sitemap()
    if (ROOT / "sitemap.xml").read_text() != sm:
        changed += 1
        if write:
            (ROOT / "sitemap.xml").write_text(sm)
    items = chrome_items()
    for lang in LANGS:
        report, issues = Counter(), []
        for it, e in zip(items, merge(items, load("chrome", lang))):
            bad = problems(e)
            report["missing" if not e.get("t") else "broken" if bad else "done"] += 1
            if e.get("t") and e.get("stale"):
                report["stale"] += 1
            if bad:
                issues.append((e["id"], it.where[:30], bad))
        totals[("chrome", lang)] = (report, len(items), issues)
    incomplete = 0
    for (key, lang), (r, n, issues) in sorted(totals.items()):
        if r["missing"] or r["stale"] or r["broken"]:
            incomplete += 1
            if not quiet:
                print(f"  {key:10} {lang}: {r['done']}/{n} translated"
                      + (f", {r['stale']} stale" if r["stale"] else "")
                      + (f", {r['missing']} missing (English shown)" if r["missing"] else "")
                      + (f", {r['broken']} broken (English shown)" if r["broken"] else ""))
                for id_, where, bad in issues[:6]:
                    print(f"      #{id_} {where}: {'; '.join(bad)}")
    return changed, incomplete


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    extra = {}
    if "--faucet" in sys.argv:
        extra["faucet"] = sys.argv[sys.argv.index("--faucet") + 1]
    if cmd == "refresh":
        return refresh(extra)
    if cmd == "status":
        _, incomplete = build(write=False, extra=extra)
        print("every page is complete in every language" if not incomplete else f"{incomplete} page/language pairs need work")
        return 0
    if cmd == "build":
        check = "--check" in sys.argv
        changed, incomplete = build(write=not check, extra=extra)
        if check:
            if changed:
                print(f"{changed} file(s) out of date — run tools/i18n.py build")
            return 1 if (changed or incomplete) else 0
        print(f"wrote {changed} file(s)" if changed else "every translated page is current")
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
