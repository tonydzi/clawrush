#!/usr/bin/env python3
"""build_slice_sessions.py: последние 1000 рабочих сессий флота -> срез «одна сессия = одна заметка»
с [[ссылками]] между сессиями, чтобы весь конвейер стенда (bench_index, gen_questions, bench_retrieve,
score, answer, arm_h) работал без переделки.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-18
updated: 2026-12-18

Источник: транскрипты Claude Code всех узлов: `_session-archive/live/<узел>/**.jsonl` (синк флота) и
`~/.claude/projects/**.jsonl` этой Студии (её в live/ нет). Субагенты (`subagents/`) не берём.
Текст сессии: реплики человека и текстовые ответы ИИ по порядку. Не берём: вызовы и выводы
инструментов, «мысли» модели, служебные вставки <system-reminder> и подобные теги.
Обрезка: реплика до MSG_CHARS, сессия до DOC_CHARS (начало важнее: там задача).

Граф: ребро A->B, если в тексте сессии A названа сессия B:
  - её номер вида S13066 / H47209 (номер берётся из названия сессии «... · S13066»);
  - её идентификатор (uuid файла транскрипта).
Ребро пишется строкой «Связанные сессии: [[<uuid>]] ...» в конец заметки; bench_index превращает
её в edges.jsonl тем же правилом [[wikilink]], что и на заметках волта.

Приватность (в срез идут только рабочие сессии):
  1. фильтр по словам личных тем (PERSONAL_RX: дети, деньги, банк, страховка, суд, здоровье, машина);
  2. leak_scan.py --profile freeschool по копиям, FAIL выкидывается целиком;
  3. наружу (в статью) идут только агрегаты.
Выход: slice/notes/<uuid>.md, slice/manifest.jsonl, slice/MANIFEST.sha256, печать сводки.
Чего НЕ делает: не трогает транскрипты и волт, не шлёт ничего наружу, не задаёт вопросов.
"""
import hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "slice"
ARCH = Path.home() / "Obsidian" / "Anton-Knowledge" / "_session-archive" / "live"
LOCAL = Path.home() / ".claude" / "projects"
LEAK = Path.home() / "Obsidian" / "_imports" / "leak_scan.py"
N_SESSIONS = 1000
PRESELECT = 40000         # сколько самых свежих файлов разбираем, чтобы после фильтров осталось 1000
TEMPLATE_KEY = 60         # первые знаки сессии, по которым узнаём робота-шаблон (одинаковое начало)
HUMAN_DOOR = "Человек: [001"  # голосовые задачи Антона через шину 001: живые, шаблонный лимит не действует
TEMPLATE_CAP = 15         # сколько сессий одного шаблона оставляем (робот не должен занять весь срез)
ART_DF = (2, 6)           # общий артефакт связывает сессии, если встречается в 2..6 сессиях среза
MSG_CHARS, DOC_CHARS = 1200, 12000
MIN_HUMAN, MIN_CHARS = 1, 1500
# Артефакт = путь проекта, скрипта или скилла, упомянутый в сессии: общий артефакт = общая работа.
ART = re.compile(r"(?:projects|skills)/[\w.-]{3,}|scripts/[\w.-]+\.py|\b[\w-]{4,}\.py\b")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
CODE = re.compile(r"\b([A-Z]\d{5})\b")
TAGS = re.compile(r"<(system-reminder|command-[a-z-]+|local-command-[a-z-]+|task-notification|"
                  r"side-sessions-event|ci-monitor-event)[^>]*>.*?</\1>", re.S)
PERSONAL_RX = re.compile(r"дет(и|ей|ям)|ребён|ребен|школ|садик|налог|банк|revolut|кредит|страхов|"
                         r"lexus|лексус|суд\b|адвокат|юрист|врач|болезн|медиц|здоровь|жена|семь[яеи]|"
                         r"паспорт|виз[аы]\b|аренд|квартир", re.I)


# Маски служебных меток флота (не личное, но leak_scan их ловит, и наружу им не место):
# имена узлов, номера Telegram-чатов, ссылки на чаты вендоров, почты, пути Windows, IP, наши аккаунты.
MASKS = [
    # published copy: our machine names come from a private env var, not from the source
    (re.compile(os.environ.get("SLICE_NODE_RX", r"(?!x)x"), re.I), "[NODE]"),
    (re.compile(r"-100\d{8,}|-\d{10}\b"), "[CHAT]"),
    (re.compile(r"https?://(?:chatgpt\.com|gemini\.google\.com|claude\.ai|grok\.com|chat\.z\.ai|"
                r"chat\.mistral\.ai)/\S+"), "[CHATLINK]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[EMAIL]"),
    (re.compile(r"[A-Z]:\\\S+"), "[PATH]"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[IP]"),
    # published copy: our account names come from a private env var, not from the source
    (re.compile(os.environ.get("SLICE_ACCT_RX", r"(?!x)x"), re.I), "[ACCT]"),
]


def mask(t):
    """Заменить служебные метки флота масками (см. MASKS); смысл текста не трогается."""
    for rx, rep in MASKS:
        t = rx.sub(rep, t)
    return t


def files():
    """Все основные транскрипты (без субагентов), самые свежие первыми, первые PRESELECT."""
    fs = [p for root in (ARCH, LOCAL) if root.exists() for p in root.rglob("*.jsonl")
          if "subagents" not in p.parts and UUID.fullmatch(p.stem)]
    fs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return fs[:PRESELECT]


def text_of(content):
    """Текст реплики: строка или текстовые блоки списка; tool_result/tool_use/thinking отбрасываются."""
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    else:
        return ""
    t = TAGS.sub("", "\n".join(parts)).strip()
    return t


def parse(path):
    """Разобрать транскрипт -> dict(sid, title, code, last, human, text) или None, если сессия пустая."""
    sid, title, last, turns, human = path.stem, "", "", [], 0
    try:
        lines = path.open(encoding="utf-8", errors="replace")
        for line in lines:
            try:
                d = json.loads(line)
            except Exception:
                continue  # оборванная строка синка не роняет разбор
            if d.get("type") == "custom-title" and d.get("customTitle"):
                title = d["customTitle"]
            if d.get("timestamp"):
                last = max(last, d["timestamp"])
            if d.get("type") not in ("user", "assistant") or d.get("isSidechain"):
                continue
            m = d.get("message") if isinstance(d.get("message"), dict) else {}
            t = text_of(m.get("content"))
            if not t or t.startswith("Caveat:"):
                continue
            if d["type"] == "user":
                human += 1
            turns.append(("Человек" if d["type"] == "user" else "ИИ") + ": " + t[:MSG_CHARS])
    except OSError:
        return None
    text = mask("\n\n".join(turns)[:DOC_CHARS])
    if human < MIN_HUMAN or len(text) < MIN_CHARS:
        return None
    c = CODE.findall(title)
    title = mask(title)
    return {"sid": sid, "title": title, "code": c[-1] if c else None, "last": last, "human": human,
            "text": text, "node": path.parts[len(ARCH.parts)] if ARCH in path.parents else "MacStudioM4"}


def failed_files(root):
    """leak_scan.py --profile freeschool по папке; вернуть множество путей с FAIL (как в build_slice)."""
    r = subprocess.run([sys.executable, str(LEAK), "--profile", "freeschool", str(root)],
                       capture_output=True, text=True)
    bad = set()
    for line in r.stdout.splitlines():
        if "FAIL" not in line or line.startswith("---"):
            continue  # строка-итог «--- leak_scan[...]: FAIL=N» путей не содержит
        m = re.search(r"(/\S+\.md)", line)
        if not m:
            raise SystemExit(f"leak_scan: FAIL-строку не разобрал, останов: {line[:120]}")
        bad.add(Path(m.group(1)).resolve())
    if r.returncode == 1 and not bad:
        raise SystemExit("leak_scan вернул FAIL, но путей не распознал: останов")
    return bad


def main():
    """Свежие сессии -> фильтр личных тем -> заметки со ссылками -> leak_scan -> 1000 -> манифест."""
    stats = {"preselected": 0, "empty": 0, "personal": 0, "leak_fail": 0}
    sess, seen_sid = [], set()
    for p in files():
        stats["preselected"] += 1
        if p.stem in seen_sid:  # одна сессия лежит в нескольких копиях (синк узлов): берём самую свежую
            stats["dup_copy"] = stats.get("dup_copy", 0) + 1
            continue
        seen_sid.add(p.stem)
        s = parse(p)
        if not s:
            stats["empty"] += 1
            continue
        if PERSONAL_RX.search(s["title"] + "\n" + s["text"]):
            stats["personal"] += 1
            continue
        sess.append(s)
    sess.sort(key=lambda s: s["last"], reverse=True)
    # робот по шаблону (одинаковое начало, цифры и hex стёрты): не больше TEMPLATE_CAP самых свежих сессий
    seen_tpl, uniq = {}, []
    for s in sess:
        k = re.sub(r"[0-9a-f]", "", s["text"][:TEMPLATE_KEY])
        seen_tpl[k] = seen_tpl.get(k, 0) + 1
        if seen_tpl[k] > TEMPLATE_CAP and not s["text"].startswith(HUMAN_DOOR):
            stats["template_dup"] = stats.get("template_dup", 0) + 1
            continue
        uniq.append(s)
    sess = uniq
    if OUT.exists():
        shutil.rmtree(OUT)  # наша временная копия, не волт
    notes = OUT / "notes"
    notes.mkdir(parents=True)
    pool = sess[: N_SESSIONS + 600]  # запас под выпадение leak_scan
    for s in pool:
        (notes / f"{s['sid']}.md").write_text(f"# {s['title'] or s['sid']}\n\n{s['text']}\n", encoding="utf-8")
    bad = failed_files(notes)
    stats["leak_fail"] = len(bad)
    kept = [s for s in pool if (notes / f"{s['sid']}.md").resolve() not in bad][:N_SESSIONS]
    keep_ids = {s["sid"] for s in kept}
    for f in notes.glob("*.md"):
        if f.stem not in keep_ids:
            f.unlink()
    code2sid = {s["code"]: s["sid"] for s in kept if s["code"]}
    # артефакты: ключ -> сессии; редкий ключ (в ART_DF сессиях) связывает их попарно в обе стороны
    by_art = {}
    for s in kept:
        for a in set(ART.findall(s["text"])):
            by_art.setdefault(a.lower(), set()).add(s["sid"])
    art_ref = {}
    for a, sids in by_art.items():
        if ART_DF[0] <= len(sids) <= ART_DF[1]:
            for x in sids:
                art_ref.setdefault(x, set()).update(sids - {x})
    n_edges, n_explicit = 0, 0
    for s in kept:
        refs = {code2sid[c] for c in CODE.findall(s["text"]) if c in code2sid}
        refs |= {u for u in UUID.findall(s["text"]) if u in keep_ids}
        refs.discard(s["sid"])
        n_explicit += len(refs)
        refs |= art_ref.get(s["sid"], set())
        if refs:
            n_edges += len(refs)
            with (notes / f"{s['sid']}.md").open("a", encoding="utf-8") as f:
                f.write("\nСвязанные сессии: " + " ".join(f"[[{r}]]" for r in sorted(refs)) + "\n")
    rows = []
    for s in kept:
        b = (notes / f"{s['sid']}.md").read_bytes()
        rows.append({"rel": f"{s['sid']}.md", "node": s["node"], "last": s["last"], "human": s["human"],
                     "sha256": hashlib.sha256(b).hexdigest(), "chars": len(b.decode("utf-8", "replace"))})
    man = OUT / "manifest.jsonl"
    man.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (OUT / "MANIFEST.sha256").write_text(hashlib.sha256(man.read_bytes()).hexdigest() + "\n")
    stats.update(kept=len(rows), edges=n_edges, explicit_refs=n_explicit, chars=sum(r["chars"] for r in rows),
                 oldest=min(r["last"] for r in rows), newest=max(r["last"] for r in rows))
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
