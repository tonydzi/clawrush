#!/usr/bin/env python3
"""Свод опыта №2 (walls-100): доли прохода по движку и по категории сайта.

Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · сессия S87974 · 2026-12-03
Вход: walls-100/<engine>.jsonl (строки bench100.py). Выход: markdown в stdout и summary100.json.
Правила счёта:
  - заход: OK = прошёл; WALL/BLOCKED/EMPTY = не прошёл; ERROR (нет HTTP-кода) = отдельная
    категория «нет кода», НЕ успех и НЕ стена, из знаменателя доли прохода не выкидывается,
    но показывается отдельно;
  - сайт для движка «прошёл», если OK минимум в 2 заходах (site_passed);
  - «стена у обоих стелс» = сайты, где camoufox и patchright-chrome-hl оба НЕ прошли
    (кандидаты на спот-чек видимым окном).
Чего не делает: не меняет вердикты прибора и не читает страницы.
"""
import json, pathlib, collections, sys
HERE = pathlib.Path(__file__).resolve().parent
ENGINES = ["pw-chromium", "pw-firefox", "camoufox", "patchright-chrome-hl", "patchright-chrome"]


RAW = "--raw" in sys.argv  # --raw: голые вердикты прибора без слоя сверки
# сайты, где ложную стену проверили глазами по snip 03.12 (слово «blocked» в обычном контенте)
FALSE_WALL_SITES = {"t.me", "granola.ai"}
ERROR_TITLES = ("tut uns leid", "lo sentimos", "error page")  # страницы-ошибки с кодом 200 (найдены 03.12)
# по итоговому URL и началу текста (вычитка Astra 03.12: блок DuckDuckGo 418 и «technical error» Facebook)
ERROR_URL_MARKERS = ("/home-error/",)
ERROR_TEXT_MARKERS = ("may be because of a technical error",)
LOGIN_MARKERS = ("sign in", "log in", "login", "signin", "/auth", "sign up")


def audit(r):
    """Слой сверки поверх classify() (bench.py не меняем). Возвращает (вердикт, пометка).

    Правило 1, ложная стена: WALL, где сработало ТОЛЬКО слово «blocked», а в заголовке его нет,
    в итоговом URL его нет и текста >=1000 символов, И сайт из списка FALSE_WALL_SITES, проверенного
    глазами 03.12 (посты Дурова на t.me, лендинг granola.ai). Такой заход считаем OK и помечаем.
    Список, а не общее правило: панель Codex 03.12 показала, что общее правило пропустило бы
    настоящую стену с пустым заголовком и «/blocked» в адресе.
    Правило 2, пометка без смены вердикта: OK, у которого заголовок или итоговый URL похож на
    страницу входа, помечаем 'login' (сайт пустил, но показал вход, а не контент).
    Правило 3, ложный проход: OK, у которого заголовок = известная страница-ошибка (Amazon
    «Tut uns Leid!»/«Lo sentimos.», eBay «Error Page»), или итоговый URL ведёт на страницу ошибки
    (DuckDuckGo /home-error/418), или в начале текста «may be because of a technical error»
    (Facebook), при коде 200, считаем EMPTY (не прошёл).
    Чего не делает: не превращает в OK ничего, кроме правила 1; капча/403 остаются как были.
    """
    v = r["verdict"]
    if RAW:
        return v, ""
    hits = r.get("wall_hits") or []
    if v == "WALL" and hits == ["blocked"] and r.get("site") in FALSE_WALL_SITES \
            and "block" not in r.get("title", "").lower() \
            and "block" not in r.get("final_url", "").lower() and r.get("text_len", 0) >= 1000:
        return "OK", "false-wall-blocked-word"
    if v == "OK" and (any(t in r.get("title", "").lower() for t in ERROR_TITLES)
                      or any(m in r.get("final_url", "").lower() for m in ERROR_URL_MARKERS)
                      or any(m in r.get("snip", "").lower() for m in ERROR_TEXT_MARKERS)):
        return "EMPTY", "false-ok-error-page"
    if v == "OK":
        blob = (r.get("title", "") + " " + r.get("final_url", "")).lower()
        if any(m in blob for m in LOGIN_MARKERS):
            return "OK", "login"
    return v, ""


def site_passed(v):
    """Сайт прошёл движку, если OK минимум в 2 заходах (из 3 основного прогона или 2 перепрогона).

    Абсолютный порог, а не доля: оборванный прогон с одной удачной записью (1/1) НЕ засчитывается
    (баг найден панелью Codex 03.12: доля OK*2 > len давала 1/1 = прошёл). И строгое большинство:
    2 OK из 4 записей не проход (вторая находка панели Codex на ретро 03.12)."""
    ok = v.count("OK")
    return ok >= 2 and ok * 2 > len(v)  # и минимум 2, и строгое большинство (панель Codex 03.12: 2 из 4 не проход)


def load(engine):
    """Все строки движка, последняя запись на (rep, site) побеждает (докачка не дублирует).

    К каждой строке добавляет raw_verdict (как записал прибор), audit_note и сверенный verdict."""
    p = HERE / f"{engine}.jsonl"
    rows = {}
    if p.exists():
        for ln in p.read_text().splitlines():
            r = json.loads(ln)
            r["raw_verdict"] = r["verdict"]
            r["verdict"], r["audit_note"] = audit(r)
            rows[(r["rep"], r["site"])] = r
    return list(rows.values())


def main():
    sites = {s["name"]: s for s in json.load(open(HERE / "sites100.json"))}
    res, per_site = {}, collections.defaultdict(dict)
    md = []
    md.append("| движок | заходов | OK | WALL | BLOCKED | EMPTY | нет кода | доля OK | сайтов прошло (>=2/3) |")
    md.append("|---|---|---|---|---|---|---|---|---|")
    for e in ENGINES:
        rows = load(e)
        if not rows:
            continue
        c = collections.Counter(r["verdict"] for r in rows)
        by = collections.defaultdict(list)
        for r in rows:
            by[r["site"]].append(r["verdict"])
        passed = {s for s, v in by.items() if site_passed(v)}
        for s, v in by.items():
            per_site[s][e] = v
        res[e] = dict(visits=len(rows), counts=dict(c), sites=len(by), sites_passed=len(passed))
        md.append(f"| {e} | {len(rows)} | {c['OK']} | {c['WALL']} | {c['BLOCKED']} | {c['EMPTY']} | {c['ERROR']} | "
                  f"{c['OK']}/{len(rows)} = {100*c['OK']/len(rows):.0f}% | {len(passed)}/{len(by)} |")
    # по категориям: сайтов прошло на движок
    cats = sorted({s["cat"] for s in sites.values()})
    md.append("\n| категория (сайтов) | " + " | ".join(e for e in ENGINES if e in res) + " |")
    md.append("|---|" + "---|" * len(res))
    for cat in cats:
        names = [n for n, s in sites.items() if s["cat"] == cat]
        cells = []
        for e in ENGINES:
            if e not in res:
                continue
            got = [n for n in names if e in per_site[n]]
            ok = sum(1 for n in got if site_passed(per_site[n][e]))
            cells.append(f"{ok}/{len(got)}")
        md.append(f"| {cat} ({len(names)}) | " + " | ".join(cells) + " |")
    # где кто не прошёл
    def bad(n, e):
        v = per_site[n].get(e)
        return v is not None and not site_passed(v)
    both = sorted(n for n in per_site if bad(n, "camoufox") and bad(n, "patchright-chrome-hl"))
    md.append("\n**Стена у обоих стелс-движков (camoufox и patchright-hl):** " + (", ".join(both) or "нет"))
    md.append("\n| сайт | " + " | ".join(e for e in ENGINES if e in res) + " |")
    md.append("|---|" + "---|" * len(res))
    for n in sorted(per_site):
        if any(bad(n, e) for e in res):
            md.append(f"| {n} | " + " | ".join(",".join({"ERROR": "X"}.get(x, x[0]) for x in per_site[n].get(e, [])) or "-" for e in ENGINES if e in res) + " |")
    codes = {e: dict(collections.Counter(r.get("status") for r in load(e) if r["verdict"] == "BLOCKED")) for e in res}
    md.append("\n**Коды отказов (BLOCKED) по движкам:** " + "; ".join(f"{e} {c}" for e, c in codes.items()))
    notes = collections.Counter()
    for e in ENGINES:
        for r in load(e):
            if r["audit_note"]:
                notes[(e, r["site"], r["audit_note"])] += 1
    md.append("\n**Слой сверки** (" + ("ВЫКЛ, --raw" if RAW else "ВКЛ") + "): " +
              ("; ".join(f"{e} {s} {n} x{k}" for (e, s, n), k in sorted(notes.items())) or "пометок нет"))
    md.append("\nлегенда ячеек: O=OK, W=WALL, B=BLOCKED, E=EMPTY, X=нет кода (сеть), по порядку заходов")
    out = dict(raw=RAW, engines=res, both_stealth_fail=both, per_site={k: dict(v) for k, v in per_site.items()})
    (HERE / ("summary100-raw.json" if RAW else "summary100.json")).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
