# marigold.cash

Holding page for **Marigold** — digital cash in fixed notes. Served via GitHub Pages at [marigold.cash](https://marigold.cash).

Static, no build step. Edit a page, push to `main`, done.

Every page carries the same header (the specimen note, with the page's title on its face and the row of buttons as tabs) and the same footer. Both come from `tools/chrome.py`, which stamps them into each page between the `chrome:header` and `chrome:footer` markers; `chrome.css` holds their styles and `rosette.svg` the flower. To change a tab, a title or the footer, edit the tool and run it:

```
python3 tools/chrome.py          # rewrite every page
python3 tools/chrome.py --check  # exit 1 if a page is stale
```

## Eight languages

Every page except the whitepaper is in English, Spanish, German, French, Italian, Portuguese, Russian and Chinese, each language at its own address: `/faq/` is English, `/es/faq/` Spanish, and so on. Search engines are told about every language of every page, and a link shared in a chat previews in its own language.

**English is the only language anybody edits.** The others are written by `tools/i18n.py` from the English page and `i18n/<page>/<lang>.json`, one entry per piece of text. Each entry keeps the English it was translated from, so after an English page changes:

```
python3 tools/i18n.py refresh   # mark exactly which entries the edit made stale
python3 tools/i18n.py status    # what is stale, missing or broken, per page and language
```

A stale entry keeps showing its old translation and a missing one shows the English, until a translator fills it in; `python3 tools/chrome.py --check` fails while either is true. `tools/chrome.py` builds the translated pages before stamping the header and footer, so it stays the one command to run.

Readers arrive in their own language: an explicit choice in the language picker is remembered, and on a first visit the browser's language decides. A translated address is never redirected away from, so a Russian link someone shared stays Russian.

The Mini App (`app/`) and its scanner have to stay at one address, because Telegram opens them by a fixed URL; they carry all eight languages and follow the language Telegram reports. The faucet page lives in the marigold repository (`faucet/src/page.html`) and works the same way, choosing from `?lang=`; after changing it, run `python3 tools/chrome.py --external faucet=<path>` and `python3 tools/i18n.py build --faucet <path>`.

## The litepaper

The litepaper is written in the marigold repository, where its prose is kept in eight languages as one page per language: `whitepaper/litepaper-web.html` and `whitepaper/litepaper-web.<lang>.html`. Edit it there, run its sync, and copy the eight files here — `litepaper-web.html` to `litepaper/index.html`, each `litepaper-web.<lang>.html` to `<lang>/litepaper/index.html` — then run the tool.
