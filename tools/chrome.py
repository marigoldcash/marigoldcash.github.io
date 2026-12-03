#!/usr/bin/env python3
"""Stamp the shared header (the note) and footer into every page, in every language.

Each page carries two marker pairs:

    <!-- chrome:header -->  ...  <!-- /chrome:header -->
    <!-- chrome:footer -->  ...  <!-- /chrome:footer -->

Everything between a pair is rewritten from the templates below; everything
else in the page is left alone. Run it from the repository root after editing
a template, a tab, a page's title, or anything English:

    python3 tools/chrome.py          # translate (tools/i18n.py build), then stamp every page
    python3 tools/chrome.py --check  # exit 1 if a page is stale or a translation is missing

The words come from tools/i18n.py — CHROME_EN in English, i18n/chrome/<lang>.json
in the other seven — so the header and footer of /es/faq/ are Spanish and
their tabs lead to the Spanish pages. The whitepaper is English only; its tab
everywhere leads to the one English page.

The litepaper is special: its title and strapline are written by
whitepaper/sync-litepaper.py in the marigold repository, one file per
language, so the tool keeps that region (the head-text block) and puts the
note around it. Edit the litepaper's design in whitepaper/litepaper-web.html
there, run the sync, and copy its eight files here as the README says.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LANGS = i18n.LANGS

# The tabs, in order: (page key, chrome string, path, class). The key names
# the page the tab is current on.
TABS = [
    ("home", "tab_take", "/#start", "take"),
    ("litepaper", "tab_litepaper", "/litepaper/", ""),
    ("whitepaper", "tab_whitepaper", "/whitepaper/", ""),
    ("faq", "tab_faq", "/faq/", ""),
    ("companies", "tab_companies", "/companies/", ""),
    ("about", "tab_about", "/about/", ""),
]

MICRO = "marigold · digital cash · " * 12

TOPBAR = (ROOT / "tools" / "topbar.html").read_text()

LANG_PATH = r"^\/(" + "|".join(LANGS) + r")(\/.*)$"

# Runs before the note paints. Restores an explicit choice of day or night;
# on an English page that also exists in other languages, sends a reader to
# their language — the one in ?lang=, else one chosen on this site before,
# else the first of the browser's languages we have. A translated address is
# never redirected away from: a Russian link someone shared stays Russian.
BOOT = """<script>
  (function () {
    var t = null; try { t = localStorage.getItem("marigold-theme"); } catch (e) {}
    if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t);
  })();
</script>"""

BOOT_REDIRECT = """<script>
  (function () {
    var root = document.documentElement;
    var t = null; try { t = localStorage.getItem("marigold-theme"); } catch (e) {}
    if (t === "dark" || t === "light") root.setAttribute("data-theme", t);
    var LANGS = %(langs)s, all = ["en"].concat(LANGS);
    if (new RegExp(%(langpath)s).test(location.pathname)) return;
    var pick = function (c) { c = String(c || "").toLowerCase().split(/[-_]/)[0]; return all.indexOf(c) >= 0 ? c : null; };
    var want = null;
    try { want = pick(new URLSearchParams(location.search).get("lang")); } catch (e) {}
    if (!want) { try { want = pick(localStorage.getItem("marigold-lang")); } catch (e) {} }
    if (!want) { var w = navigator.languages || [navigator.language]; for (var i = 0; i < w.length && !want; i++) want = pick(w[i]); }
    if (!want || want === "en") return;
    // the litepaper once kept every language in one page, with anchors like
    // #phone-de; a link made then still lands on the right section
    var hash = location.hash.replace(new RegExp("-" + want + "$"), "");
    location.replace("/" + want + location.pathname + hash);
  })();
</script>"""

# The day/night button and the language picker. On a page with its own
# address per language the picker goes to the same page in the other
# language; on a page that carries every language (the faucet) it reloads
# with ?lang=. Either way the choice is remembered for the next visit.
TOGGLE = """<script>
  (function () {
    var root = document.documentElement, btn = document.getElementById("themeBtn");
    var dark = function () {
      var chosen = root.getAttribute("data-theme");
      return chosen ? chosen === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    };
    var apply = function () { btn.setAttribute("aria-pressed", dark() ? "true" : "false"); };
    apply();
    btn.addEventListener("click", function () {
      var next = dark() ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("marigold-theme", next); } catch (e) {}
      apply();
    });
    var sel = document.getElementById("langSel");
    if (!sel || sel.parentNode.hidden) return;
    var inline = sel.getAttribute("data-mode") === "inline";
    var m = location.pathname.match(new RegExp(%(langpath)s));
    var rest = m ? m[2] : location.pathname;
    if (inline) { var h = (root.getAttribute("lang") || "en").split("-")[0]; if (h) sel.value = h; }
    sel.addEventListener("change", function () {
      var l = sel.value;
      try { localStorage.setItem("marigold-lang", l); } catch (e) {}
      if (inline) { var u = new URL(location.href); u.searchParams.set("lang", l); location.href = u.href; return; }
      location.href = (l === "en" ? "" : "/" + l) + rest + location.hash;
    });
  })();
</script>"""

PAGES = {
    "index.html": dict(key="home", serial="000001", compact=False, wordmark_h1=True,
                       tagline="home_tagline", status="home_status", status_href="#start", languages=True),
    "litepaper/index.html": dict(key="litepaper", serial="000002", compact=True, slot=True, inband=True,
                                 status="litepaper_status", languages=True),
    "whitepaper/index.html": dict(key="whitepaper", serial="000003", compact=True,
                                  title_en="The Whitepaper", tag_en="the full technical paper, testnet edition",
                                  status_en="Whitepaper · testnet edition"),
    "faq/index.html": dict(key="faq", serial="000004", compact=True, title="faq_title", tag="faq_tag",
                           status="faq_status", languages=True),
    "companies/index.html": dict(key="companies", serial="000005", compact=True, title="companies_title",
                                 tag="companies_tag", status="companies_status", languages=True),
    "about/index.html": dict(key="about", serial="000006", compact=True, title="about_title", tag="about_tag",
                             status="about_status", languages=True),
}

# Pages served from another host carry the same chrome with absolute links.
# They live in other repositories, so they are stamped on request:
#   python3 tools/chrome.py --external faucet=/path/to/faucet/src/page.html
# The faucet carries all eight languages in one page (tools/i18n.py inline
# mode); its chrome is stamped in English with every word tagged, and the
# page's own language script swaps them.
EXTERNAL = {
    "faucet": dict(key="faucet", serial="000007", compact=True, base="https://marigold.cash",
                   title="faucet_title", tag="faucet_tag", status="faucet_status", languages=True, inline=True),
}


def localized(href: str, lang: str) -> str:
    path, _, frag = href.partition("#")
    if lang == "en" or path not in i18n.LOCAL_PATHS:
        return href
    return f"/{lang}{path}" + (f"#{frag}" if frag else "")


def tag(cfg, key):
    """In the faucet's one-page-many-languages chrome, every word says which string it is."""
    return f' data-i18n-chrome="{key}"' if cfg.get("inline") else ""


def tabs_html(cfg: dict, S: dict, lang: str) -> str:
    """The front page's first tab is the gold "Take a note"; every other page
    has a plain "Home" there and shows its own tab in gold instead."""
    out, current = [], cfg["key"]
    for key, label_key, href, cls in TABS:
        if key == "home" and current != "home":
            label_key, href, cls = "tab_home", "/", ""
        attrs = f' class="{cls}"' if cls else ""
        if key == current and key != "home":
            attrs += ' aria-current="page"'
        out.append(f'        <a{attrs} href="{localized(href, lang)}"{tag(cfg, label_key)}>{S[label_key]}</a>')
    return "\n".join(out)


def topbar_html(cfg: dict, S: dict, lang: str) -> str:
    bar = TOPBAR
    if not cfg.get("languages"):
        bar = bar.replace('<label class="langpick">', '<label class="langpick" hidden>')
    if cfg.get("inline"):
        bar = bar.replace('<select id="langSel"', '<select id="langSel" data-mode="inline"')
    bar = re.sub(r'(<span class="sr" id="themeLabel")>.*?</span>', lambda m: f'{m.group(1)}{tag(cfg, "theme_label")}>{S["theme_label"]}</span>', bar)
    bar = re.sub(r'(<span class="sr" id="langLabel")>.*?</span>', lambda m: f'{m.group(1)}{tag(cfg, "lang_label")}>{S["lang_label"]}</span>', bar)
    # the reader's language is selected without any script
    bar = bar.replace(' selected>', '>').replace(f'<option value="{lang}">', f'<option value="{lang}" selected>')
    return bar


def header_html(cfg: dict, lang: str, slot: str = "") -> str:
    S = i18n.chrome_strings(lang)
    compact = " compact" if cfg.get("compact") else ""
    home = localized("/", lang)
    if cfg.get("wordmark_h1"):
        wordmark = '<h1 class="wordmark">Marigold</h1>'
    else:
        wordmark = f'<p class="wordmark"><a href="{home}">Marigold</a></p>'
    face = [wordmark]
    if cfg.get("slot"):
        face.append(slot.rstrip("\n"))
    else:
        title = S[cfg["title"]] if cfg.get("title") else cfg.get("title_en")
        if title:
            face.append(f'<h1 class="title"{tag(cfg, cfg.get("title", ""))}>{title}</h1>')
        if cfg.get("tagline"):
            face.append(f'<p class="tagline">{S[cfg["tagline"]].replace("<br>", "<br>" + chr(10) + "      ")}</p>')
        tagline = S[cfg["tag"]] if cfg.get("tag") else cfg.get("tag_en")
        if tagline:
            face.append(f'<p class="tag"{tag(cfg, cfg.get("tag", ""))}>{tagline}</p>')
    face.append('<div class="divider" aria-hidden="true"></div>')
    status = S[cfg["status"]] if cfg.get("status") else cfg["status_en"]
    if cfg.get("status_href"):
        status = f'<a href="{cfg["status_href"]}">{status}</a>'
    face.append(f'<p class="status"{tag(cfg, cfg.get("status", ""))}>{status}</p>')
    face.append(f'<nav class="ways" aria-label="{S["pages_label"]}">\n{tabs_html(cfg, S, lang)}\n      </nav>')
    face_html = "\n\n      ".join(face)
    translated = cfg.get("languages") and not cfg.get("inline")
    if translated:
        boot = BOOT_REDIRECT % {"langs": i18n.json.dumps(LANGS), "langpath": i18n.json.dumps(LANG_PATH)}
    else:
        boot = BOOT
    toggle = TOGGLE % {"langpath": i18n.json.dumps(LANG_PATH)}
    return f"""<!-- chrome:header -->
{boot}
{topbar_html(cfg, S, lang)}<div class="sky">
  <header class="note{compact}" aria-label="{S["note_label"]}">
    <div class="micro top" aria-hidden="true">{MICRO}</div>

    <span class="corner tl" aria-hidden="true">1</span>
    <span class="corner tr" aria-hidden="true">10</span>
    <span class="corner bl" aria-hidden="true">100</span>
    <span class="corner br" aria-hidden="true">1000</span>

    <div class="face">
      <img class="rosette" src="/rosette.svg" width="118" height="118" alt="{S["flower_alt"]}">

      {face_html}
    </div>

    <div class="serial-row" aria-hidden="true">
      <span>Nº {cfg["serial"]} — <span{tag(cfg, "specimen")}>{S["specimen"]}</span></span>
      <span>marigold.cash</span>
    </div>

    <div class="micro bottom" aria-hidden="true">{MICRO}</div>
  </header>
</div>
{toggle}
<!-- /chrome:header -->"""


def footer_html(cfg: dict, lang: str) -> str:
    S = i18n.chrome_strings(lang)
    L = lambda p: localized(p, lang)  # noqa: E731
    t = lambda k: tag(cfg, k)          # noqa: E731
    # the litepaper has its own translated lead and its own green band, so its
    # links sit inside that band under a hairline
    lead = "" if cfg.get("inband") else f"""    <p class="lead">
      <a href="{L('/')}">marigold.cash</a> &middot; <a href="https://marigoldcash.t.me">marigoldcash.t.me</a><br>
      <span{t('footer1')}>{S['footer1']}</span><br>
      <span{t('footer2')}>{S['footer2']}</span>
    </p>
    <hr>
"""
    cls = " inband" if cfg.get("inband") else ""
    return f"""<!-- chrome:footer -->
<footer class="site-foot{cls}">
  <div class="inner">
{lead}    <ul class="links">
      <li><a href="{L('/')}"{t('tab_home')}>{S['tab_home']}</a></li>
      <li><a href="{L('/litepaper/')}"{t('tab_litepaper')}>{S['tab_litepaper']}</a></li>
      <li><a href="/whitepaper/"{t('tab_whitepaper')}>{S['tab_whitepaper']}</a></li>
      <li><a href="{L('/faq/')}"{t('tab_faq')}>{S['tab_faq']}</a></li>
      <li><a href="{L('/companies/')}"{t('tab_companies')}>{S['tab_companies']}</a></li>
      <li><a href="{L('/about/')}"{t('tab_about')}>{S['tab_about']}</a></li>
    </ul>
    <ul class="links">
      <li><a href="https://github.com/marigoldcash">GitHub</a></li>
      <li><a href="https://x.com/marigoldcash">X</a></li>
      <li><a href="https://www.youtube.com/@marigoldcash">YouTube</a></li>
      <li><a href="https://marigoldcash.t.me">Telegram</a></li>
    </ul>
  </div>
</footer>
<a class="to-top" href="#top" id="toTop" aria-label="{S['to_top']}" hidden>
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
</a>
<script>
  (function () {{
    var b = document.getElementById("toTop"); if (!b) return;
    var show = function () {{ b.hidden = (window.scrollY || document.documentElement.scrollTop) < 600; }};
    window.addEventListener("scroll", show, {{ passive: true }}); show();
    b.addEventListener("click", function (e) {{
      e.preventDefault();
      var smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.scrollTo({{ top: 0, behavior: smooth ? "smooth" : "auto" }});
    }});
  }})();
</script>
<!-- /chrome:footer -->"""


def region(text: str, name: str):
    a = text.find(f"<!-- chrome:{name} -->")
    b = text.find(f"<!-- /chrome:{name} -->")
    if a < 0 or b < 0:
        return None
    return a, b + len(f"<!-- /chrome:{name} -->")


def litepaper_slot(text: str) -> str:
    a = text.find('<div class="head-text" data-lang="')
    if a < 0:
        sys.exit("litepaper: the head-text block is missing")
    b = text.find("</div>", a) + len("</div>")
    return text[a:b]


def css_version() -> str:
    import hashlib
    return hashlib.sha256((ROOT / "chrome.css").read_bytes()).hexdigest()[:8]


def absolute(html: str, base: str) -> str:
    """Site-relative links and the flower, made absolute for a page on another host."""
    html = re.sub(r'href="/(?!/)', f'href="{base}/', html)
    return html.replace('src="/rosette.svg"', f'src="{base}/rosette.svg"')


def stamp(path: Path, cfg: dict, lang: str = "en") -> str:
    text = path.read_text()
    base = cfg.get("base", "")
    # the stylesheet link carries a hash of the sheet, so a change to chrome.css
    # is never shown with a browser's cached copy of the old one
    text = re.sub(r'href="(?:https://marigold\.cash)?/chrome\.css[^"]*"', f'href="{base}/chrome.css?v={css_version()}"', text, count=1)
    slot = litepaper_slot(text) if cfg.get("slot") else ""
    for name, html in (("header", header_html(cfg, lang, slot)), ("footer", footer_html(cfg, lang))):
        if base:
            html = absolute(html, base)
        r = region(text, name)
        if r is None:
            sys.exit(f"{path}: chrome:{name} markers are missing")
        text = text[: r[0]] + html + text[r[1] :]
    return text


def targets():
    """Every page and language that gets chrome: (path, config, language)."""
    for rel, cfg in PAGES.items():
        yield rel, cfg, "en"
        if cfg.get("languages"):
            for lang in LANGS:
                yield f"{lang}/{rel}", cfg, lang


def main() -> int:
    check = "--check" in sys.argv
    if "--external" in sys.argv:
        name, _, where = sys.argv[sys.argv.index("--external") + 1].partition("=")
        path = Path(where)
        path.write_text(stamp(path, EXTERNAL[name]))
        print(f"stamped: {path}")
        return 0
    changed, incomplete = i18n.build(write=not check)
    stale = 0
    for rel, cfg, lang in targets():
        path = ROOT / rel
        if not path.exists():
            if lang == "en" or cfg["key"] != "litepaper":
                sys.exit(f"{path} is missing")
            print(f"missing: {rel} — copy the litepaper's {lang} file in from the marigold repository")
            stale += 1
            continue
        new = stamp(path, cfg, lang)
        if new != path.read_text():
            stale += 1
            if check:
                print(f"stale: {rel}")
            else:
                path.write_text(new)
                print(f"stamped: {rel}")
    if check and (stale or changed or incomplete):
        return 1
    if not stale and not changed:
        print("every page is current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
