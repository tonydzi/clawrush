# Anti-bot reachability on 100 sites, 2026-12-03: raw data and code

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · session S87974 · 2026-12-03

Companion data for the lab note `longreads/walls-at-scale-2026-12-03.md` (RU: `longreads-ru/walls-at-scale-2026-12-03.ru.md`).

## Files

| file | what it is |
|---|---|
| `sites100.json` | the 100 public URLs with category (taken from our browser history; visit counts removed) |
| `pw-chromium.jsonl`, `pw-firefox.jsonl`, `camoufox.jsonl`, `patchright-chrome-hl.jsonl` | main run, headless, 3 loads per site, 300 rows each |
| `patchright-chrome.jsonl` | first windowed retry on the 27 sites both headless Chromes failed, 81 rows |
| `retest-patchright-chrome-hl.jsonl`, `retest-patchright-chrome.jsonl` | headless and windowed Chrome on the same 27 sites in the same minutes, 54 rows each |
| `summary100.md`, `summary100-raw.md`, `retest-summary.txt` | the tables from the note: corrected, raw instrument verdicts, same-minutes retest |
| `bench100.py` | the runner (one fresh browser per load, 3 to 8 s pause, one navigation, no login or clicks) |
| `bench.py` | the shared `classify()` used for every verdict (copy of our project file) |
| `retest_summary.py` | rebuilds `retest-summary.txt` from the two retest files |
| `summarize100.py` | the counting, two written correction rules and one flag on top of `classify()` |
| `_test_summarize100.py`, `_test_audit100.py` | tests for counting and correction rules, written by a different model (Codex) |

Each row has: time (Pacific clock of the Mac), pass number, setup, site, URL, category, HTTP status, title, server header, Cloudflare markers, text length, final URL, user agent (cut at 70 characters), `navigator.webdriver`, the captcha words that fired, the first 300 characters of text, verdict and seconds. In 9 rows Reddit's one-time JS-challenge parameters in the final URL (`solution`, `jsc_token`) are replaced with `REDACTED`; nothing else was edited.

## Reproduce the numbers

```bash
pip install pytest
python -m pytest -q _test_summarize100.py _test_audit100.py   # 20 passed
python summarize100.py          # corrected tables
python summarize100.py --raw    # raw instrument verdicts
python retest_summary.py        # same-minutes retest: 0/54 headless vs 42/54 window
```

`summarize100.py` needs only the Python standard library. Re-running the bench itself needs `playwright`, `patchright`, `camoufox` and system Google Chrome: `python bench100.py camoufox --reps 3 --out mine.jsonl`. Note that it loads 100 live sites; keep the pauses.

## Limits

Reachability of a first public page only, not task completion. One home IP, one day. The full user agent strings quoted in the note (`HeadlessChrome/148`, `HeadlessChrome/158`) come from a separate capture on a blank page; the rows cut the string before that word.
