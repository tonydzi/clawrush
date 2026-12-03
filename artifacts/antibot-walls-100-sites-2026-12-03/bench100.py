#!/usr/bin/env python3
"""Опыт №2: антибот-стены на 100 сайтах из нашей истории браузера (reachability-бенч).

Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · сессия S87974 · 2026-12-03
Что делает: открывает публичную страницу каждого сайта из sites100.json свежим браузером
выбранного движка, пишет одну строку JSON на заход в <engine>.jsonl (те же поля, что
walls2.jsonl, плюс url/cat/final_url), вердикт ставит classify() из ../bench.py (не меняя его).
Движки:
  pw-chromium           Playwright Chromium headless (базлайн-контроль, ожидаем стены)
  pw-firefox            Playwright Firefox headless
  camoufox              Camoufox headless (Firefox против отпечатков)
  patchright-chrome-hl  patchright + системный Chrome, headless
  patchright-chrome     то же в видимом окне (только для спот-чека по --only)
Бережём домашний IP: только GET публичной страницы, без входов/кликов/капчи; пауза 3-8 с
между заходами, детерминированная от номера захода (без random); порядок rep -> site, так что
один домен повторяется не чаще раза за проход по всем 100.
Докачка: строки, уже записанные в out (engine, rep, site), пропускаются, поэтому прогон можно
перезапустить после обрыва. Чего НЕ делает: не проверяет выполнение задачи, не зовёт LLM.
Usage: bench100.py ENGINE [--reps 3] [--only a,b] [--out FILE] [--offset N]
"""
import json, sys, time, argparse, pathlib, tempfile, shutil
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))  # public copy: bench.py sits next to this file; in our project it is one level up
from bench import classify, WALL_WORDS  # единый строгий классификатор, тот же что в опыте №1


def pause_for(i):
    """Пауза перед заходом номер i: 3.0..8.0 с, детерминированно (простое число как перемешивание)."""
    return 3.0 + ((i * 7919) % 51) / 10.0


def grab(pg, r):
    """Снимает поля страницы после загрузки: код, заголовок, заголовки CF, длина текста, вердикт."""
    pg.wait_for_timeout(3000)
    h = r.headers if r else {}
    text = pg.inner_text("body") if pg.query_selector("body") else ""
    st = r.status if r else None
    title = pg.title()
    return dict(status=st, title=title[:80], server=h.get("server"),
                cf_mitigated=h.get("cf-mitigated"), cf_ray=bool(h.get("cf-ray")),
                text_len=len(text), final_url=pg.url[:160],
                ua=pg.evaluate("navigator.userAgent")[:70],
                webdriver=pg.evaluate("navigator.webdriver"),
                # для ручной сверки ложных WALL: какие стоп-слова сработали и начало текста
                wall_hits=[w for w in WALL_WORDS if w in (title + " " + text[:3000] + " " + pg.url).lower()],
                snip=" ".join(text[:300].split()),
                verdict=classify(st, title, text, pg.url))


def visit(engine, url):
    """Один заход в СВЕЖЕМ браузере (без общих кук между заходами); возвращает dict полей."""
    tmp = None
    try:
        if engine == "camoufox":
            from camoufox.sync_api import Camoufox
            with Camoufox(headless=True) as b:
                pg = b.new_page()
                return grab(pg, pg.goto(url, wait_until="domcontentloaded", timeout=30000))
        if engine.startswith("patchright"):
            from patchright.sync_api import sync_playwright as pr
            tmp = tempfile.mkdtemp(prefix="pr100-")
            with pr() as p:
                ctx = p.chromium.launch_persistent_context(
                    user_data_dir=tmp, channel="chrome", headless=engine.endswith("-hl"), no_viewport=True)
                try:
                    pg = ctx.new_page()
                    return grab(pg, pg.goto(url, wait_until="domcontentloaded", timeout=30000))
                finally:
                    ctx.close()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            if engine == "pw-chromium":
                b = p.chromium.launch(headless=True)
            elif engine == "pw-firefox":
                b = p.firefox.launch(headless=True)
            else:
                raise SystemExit(f"unknown engine {engine}")
            try:
                pg = b.new_context().new_page()
                return grab(pg, pg.goto(url, wait_until="domcontentloaded", timeout=30000))
            finally:
                b.close()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)  # временный профиль patchright, наш же


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("engine")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--only", default="", help="через запятую имена сайтов (спот-чек)")
    ap.add_argument("--offset", type=int, default=0, help="сдвиг старта по списку, чтобы параллельные движки не били в один домен разом")
    ap.add_argument("--out")
    a = ap.parse_args()
    sites = json.load(open(HERE / "sites100.json"))
    if a.only:
        keep = set(a.only.split(","))
        sites = [s for s in sites if s["name"] in keep]
    n = len(sites)
    sites = sites[a.offset % n:] + sites[:a.offset % n] if n else sites
    out = pathlib.Path(a.out or HERE / f"{a.engine}.jsonl")
    done = set()
    if out.exists():
        for ln in out.read_text().splitlines():
            try:
                r = json.loads(ln); done.add((r["engine"], r["rep"], r["site"]))
            except Exception:
                pass
    i = 0
    with open(out, "a") as f:
        for rep in range(a.reps):
            for s in sites:
                if (a.engine, rep, s["name"]) in done:
                    continue
                rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "rep": rep, "engine": a.engine,
                       "site": s["name"], "url": s["url"], "cat": s["cat"]}
                t0 = time.time()
                try:
                    rec.update(visit(a.engine, s["url"]))
                except Exception as e:
                    rec.update(status=None, verdict="ERROR", err=str(e)[:150])
                rec["sec"] = round(time.time() - t0, 1)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
                print(rep, s["name"], a.engine, rec.get("status"), rec["verdict"], rec.get("err", "")[:60], flush=True)
                i += 1
                time.sleep(pause_for(i))


if __name__ == "__main__":
    main()
