#!/usr/bin/env python3
"""BrowserBase vs local headless engines: reachability + bot-wall bench.

What it does: for each (engine, site) opens the URL, records HTTP status,
final URL, time to load, visible text length and whether a challenge/captcha
wall is detected (keyword + title heuristics). Public, logged-out pages only:
no credentials, no form submits, no captcha solving by us.
Engines: pw-chromium (headless), pw-chromium-shell, pw-firefox? (if installed),
chrome-headless (system Chrome), and browserbase (only if BROWSERBASE_API_KEY and
BROWSERBASE_PROJECT_ID are set; optional advanced stealth / captcha solving).
Does NOT claim a site "works" beyond: page loaded, not a challenge page.
Usage: bench.py ENGINE [--sites sites.json] [--out results/ENGINE.jsonl]
"""
import json, os, sys, time, argparse, pathlib
from playwright.sync_api import sync_playwright

WALL_WORDS = ["captcha", "verify you are human", "just a moment", "access denied",
              "unusual traffic", "are you a robot", "attention required", "blocked",
              "checking your browser", "press & hold", "security check", "cf-chl",
              "verifying you are human", "please enable javascript",
              # updated: 2026-12-03 (S62701): Reddit «Prove your humanity» (200, ~240 симв.)
              # раньше проходила как OK: 10 ложных успехов patchright в walls2.jsonl (нашла Astra)
              "prove your humanity"]
HERE = pathlib.Path(__file__).parent


def classify(status, title, text, url):
    """Label one page load: ERROR, BLOCKED, WALL, EMPTY or OK (see comments below)."""
    # updated: 2026-12-03 (S70691). Строгий классификатор без дыр ложного прохода (панель Codex,
    # раунды 3-4 нашли 4 края: 403 с длинным телом, HTTP 500, длинная страница-капча).
    # Порядок строгий, статус-первым: сетевой сбой -> ERROR; ЛЮБОЙ HTTP >=400 (4xx и 5xx) ->
    # BLOCKED (код отказа важнее длины тела); стоп-слово капчи в тексте -> WALL НЕЗАВИСИМО от
    # длины; слишком короткое тело -> EMPTY; иначе OK. Вход: HTTP-код (или None), заголовок,
    # текст body, URL. Выход: одна метка. Чего НЕ делает: не решает капчу, не грузит страницу,
    # не отличает «мягкий» баннер согласия от жёсткой стены (это дело следующего слоя).
    blob = (title + " " + text[:3000] + " " + url).lower()
    hits = [w for w in WALL_WORDS if w in blob]
    if status is None:               # сеть не ответила кодом вовсе
        return "ERROR"
    if status >= 400:                # любой отказ сервера (403/429/500/503/...) = блок
        return "BLOCKED"
    if hits:                         # маркер капчи/стены в тексте, длина больше не отменяет
        return "WALL"
    if len(text) < 200:              # пустая болванка
        return "EMPTY"
    return "OK"


def launch(p, engine):
    """Returns (browser, close_fn, extra_info)."""
    # updated: 2026-12-03. One branch per engine name; local engines are headless Playwright,
    # browserbase* connects over CDP to a cloud session (needs API key + project id in env).
    if engine == "pw-chromium":
        b = p.chromium.launch(headless=True)
        return b, (lambda: b.close()), {}
    if engine == "chrome-headless":
        b = p.chromium.launch(headless=True, channel="chrome")
        return b, (lambda: b.close()), {}
    if engine == "pw-firefox":
        b = p.firefox.launch(headless=True)
        return b, (lambda: b.close()), {}
    if engine.startswith("browserbase"):
        from browserbase import Browserbase
        bb = Browserbase(api_key=os.environ["BROWSERBASE_API_KEY"])
        settings = {}
        if engine == "browserbase-adv":
            settings = {"advancedStealth": True, "solveCaptchas": True}
        sess = bb.sessions.create(project_id=os.environ["BROWSERBASE_PROJECT_ID"],
                                  browser_settings=settings)
        b = p.chromium.connect_over_cdp(sess.connect_url)
        def close():
            try: b.close()
            finally:
                try: bb.sessions.update(sess.id, project_id=os.environ["BROWSERBASE_PROJECT_ID"], status="REQUEST_RELEASE")
                except Exception: pass
        return b, close, {"session_id": sess.id}
    raise SystemExit(f"unknown engine {engine}")


def run(engine, sites, out):
    """Open every site once with ENGINE and write one JSON row per load to OUT (no LLM)."""
    # updated: 2026-12-03. Each row carries status, title, text length and classify() verdict.
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p, open(out, "w") as f:
        b, close, extra = launch(p, engine)
        try:
            ctx = b.contexts[0] if engine.startswith("browserbase") and b.contexts else b.new_context()
            for s in sites:
                page = ctx.pages[0] if engine.startswith("browserbase") and ctx.pages else ctx.new_page()
                rec = {"engine": engine, "site": s["name"], "url": s["url"], "kind": s.get("kind", "site")}
                t0 = time.time()
                try:
                    r = page.goto(s["url"], wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(3000)
                    status = r.status if r else None
                    title = page.title()
                    text = page.inner_text("body")[:20000]
                    rec.update(status=status, final_url=page.url, title=title[:120],
                               text_len=len(text), verdict=classify(status, title, text, page.url),
                               ua=page.evaluate("navigator.userAgent")[:100],
                               webdriver=page.evaluate("navigator.webdriver"))
                    if s.get("probe"):
                        rec["probe"] = text[:s["probe"]]
                except Exception as e:
                    rec.update(status=None, verdict="ERROR", error=str(e)[:200])
                rec["sec"] = round(time.time() - t0, 1)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
                print(engine, s["name"], rec["verdict"], rec.get("status"), rec["sec"], flush=True)
                if not engine.startswith("browserbase"):
                    page.close()
        finally:
            close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("engine")
    ap.add_argument("--sites", default=str(HERE / "sites.json"))
    ap.add_argument("--out")
    a = ap.parse_args()
    sites = json.load(open(a.sites))
    run(a.engine, sites, pathlib.Path(a.out or HERE / "results" / f"{a.engine}.jsonl"))
