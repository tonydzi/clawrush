#!/usr/bin/env python3
"""gen_questions.py: собрать 1000 вопросов с эталоном для graph-RAG бенчмарка.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-18 (копия для стенда сессий: размеры групп из env, grok через cursor-agent в пустой папке)

Три группы (размеры по протоколу):
  fact       400  вопрос по одной заметке; эталон gold_sets=[[nid]]
  multihop   400  вопрос по паре заметок A->B, связанных [[wikilink]]; эталон [[A,B]] (нужны обе)
  structural 200  «какие заметки ссылаются на T» без модели, 0 токенов; эталон = все входящие (2-4 шт.)
Вопросы fact/multihop пишут чужие модели по подпискам через llm_ask.py, рельсы по кругу
(codex, glm, gemini, grok), чтобы перекос одного автора не решал исход. Автор вопроса пишется в строку.
Выход: questions.jsonl (дописывается, можно продолжить после обрыва: готовые пачки пропускаются).
Чего НЕ делает: не проверяет качество эталона (это audit_gold.py) и не гоняет поиск.
"""
import json, os, random, re, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOTES = HERE / "slice" / "notes"
OUT = HERE / "questions.jsonl"
SEED = 20261208
# рельсы по кругу; GEN_RAILS переопределяет (08.12: grok CLI на Студии не стоит, его пачки падали)
import os
RAILS = os.environ.get("GEN_RAILS", "glm,gemini,grok,agy").split(",")
LLM = Path.home() / ".claude" / "scripts" / "llm_ask.py"
# 18.12: на срезе сессий кандидатов «2-4 входящих» всего 141, поэтому 430/430/140 = 1000
N_FACT, N_MH, N_ST = (int(os.environ.get(k, d)) for k, d in (("N_FACT", 400), ("N_MH", 400), ("N_ST", 200)))
GROK_CWD = Path("/tmp/grok-empty-cwd")  # пустая папка: модель не видит questions.jsonl с эталоном
FACT_PER_CALL, MH_PER_CALL = 8, 4
TRIM = 2500
LOCK = threading.Lock()

RULES = ("Правила: вопрос на русском; НЕ называй заголовок заметки и не копируй из неё фразу длиннее "
         "4 слов подряд (перефразируй); ответ короткий (до 25 слов) и проверяемый по тексту; если по "
         "заметке нельзя задать содержательный вопрос, верни для неё null. Ответь ТОЛЬКО JSON-массивом.")


def load():
    """Заметки среза (id -> текст) и рёбра из index/edges.jsonl."""
    notes = {str(p.relative_to(NOTES)): p.read_text(encoding="utf-8", errors="replace")
             for p in sorted(NOTES.rglob("*.md"))}
    edges = [json.loads(l) for l in (HERE / "index" / "edges.jsonl").read_text().splitlines()]
    return notes, edges


def ask(rail: str, prompt: str) -> str:
    """Один вызов модели по подписке. Возвращает текст ответа ('' при сбое рельсы).
    grok идёт через cursor-agent (на Студии нет grok CLI, в Cursor grok входит в недельный лимит)."""
    if rail == "grok":
        GROK_CWD.mkdir(exist_ok=True)
        try:
            r = subprocess.run(["cursor-agent", "-p", "--trust", "--mode", "ask", "--model", "grok-4.7-high", prompt],
                               cwd=GROK_CWD, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return ""
        return r.stdout if r.returncode == 0 else ""
    r = subprocess.run([sys.executable, str(LLM), "--rails", rail, "--mode", "first", "--timeout", "300",
                        "--no-principles", "-"], input=prompt, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def parse_array(text: str):
    """Достать первый JSON-массив из ответа модели; None, если его нет или он битый."""
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return None
    try:
        v = json.loads(m.group(0))
        return v if isinstance(v, list) else None
    except json.JSONDecodeError:
        return None


def done_batches():
    """Номера пачек, уже записанных в questions.jsonl (для продолжения после обрыва)."""
    if not OUT.exists():
        return set()
    # сбойные пачки (failed) не считаются сделанными: повторный запуск их перегенерит
    return {r["batch"] for r in map(json.loads, filter(str.strip, OUT.read_text().splitlines()))
            if not r.get("failed")}


def write(rows):
    """Дописать строки в questions.jsonl под замком (пачки идут из 4 нитей)."""
    with LOCK, OUT.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def fact_job(b, ids, notes):
    """Пачка fact: FACT_PER_CALL заметок -> по вопросу на каждую."""
    rail = RAILS[b % len(RAILS)]
    body = "\n\n".join(f"### ЗАМЕТКА {i}\n{notes[n][:TRIM]}" for i, n in enumerate(ids))
    prompt = (f"Ниже {len(ids)} заметок. Для КАЖДОЙ придумай один вопрос, ответ на который есть только в ней. "
              f"{RULES} Формат: [{{\"i\":0,\"q\":\"...\",\"a\":\"...\"}}, ...]\n\n{body}")
    arr = parse_array(ask(rail, prompt)) or []
    rows = []
    for x in arr:
        if isinstance(x, dict) and isinstance(x.get("i"), int) and 0 <= x["i"] < len(ids) and x.get("q"):
            rows.append({"batch": f"F{b}", "group": "fact", "q": x["q"], "a": x.get("a", ""),
                         "gold_sets": [[ids[x["i"]]]], "author": rail})
    write(rows or [{"batch": f"F{b}", "group": "fact", "q": None, "author": rail, "failed": True}])


def mh_job(b, pairs, notes):
    """Пачка multihop: MH_PER_CALL пар A->B -> вопрос, которому нужны ОБЕ заметки."""
    rail = RAILS[b % len(RAILS)]
    # обе заметки целиком до TRIM: модель обязана взять по факту из каждой (from_a/from_b для аудита)
    body = "\n\n".join(f"### ПАРА {i}\n--- A ---\n{notes[a][:TRIM]}\n--- B ---\n{notes[c][:TRIM]}"
                       for i, (a, c) in enumerate(pairs))
    prompt = (f"Ниже {len(pairs)} пар связанных заметок (A ссылается на B). Для КАЖДОЙ пары придумай вопрос, "
              f"для ответа на который нужны факты ИЗ ОБЕИХ заметок (одной не хватает). {RULES} "
              f"Формат: [{{\"i\":0,\"q\":\"...\",\"a\":\"...\",\"from_a\":\"что берём из A\",\"from_b\":\"что из B\"}}]"
              f"\n\n{body}")
    arr = parse_array(ask(rail, prompt)) or []
    rows = []
    for x in arr:
        if isinstance(x, dict) and isinstance(x.get("i"), int) and 0 <= x["i"] < len(pairs) and x.get("q"):
            a, c = pairs[x["i"]]
            rows.append({"batch": f"M{b}", "group": "multihop", "q": x["q"], "a": x.get("a", ""),
                         "gold_sets": [[a, c]], "author": rail,
                         "from_a": x.get("from_a", ""), "from_b": x.get("from_b", "")})
    write(rows or [{"batch": f"M{b}", "group": "multihop", "q": None, "author": rail, "failed": True}])


def structural(notes, edges, rnd):
    """Структурные вопросы без модели: «какие заметки ссылаются на T» при 2-4 входящих ссылках."""
    back = {}
    for e in edges:
        back.setdefault(e["dst"], set()).add(e["src"])
    cand = sorted(t for t, s in back.items() if 2 <= len(s) <= 4)
    rnd.shuffle(cand)
    rows = []
    for t in cand[:N_ST]:
        title = Path(t).stem
        rows.append({"batch": "S", "group": "structural",
                     "q": f"Какие заметки ссылаются на заметку «{title}»?", "a": "; ".join(sorted(back[t])),
                     "gold_sets": [sorted(back[t])], "author": "code", "target": t})
    return rows


def main():
    """Структурные вопросы кодом, затем пачки fact и multihop параллельно; итоговый счёт по группам."""
    rnd = random.Random(SEED)
    notes, edges = load()
    done = done_batches()
    if "S" not in done:
        write(structural(notes, edges, rnd))
    rnd = random.Random(SEED + 1)  # отдельный поток случайности: структурные не сдвигают выбор fact
    fact_ids = sorted(n for n, t in notes.items() if len(t) >= 400)
    rnd.shuffle(fact_ids)
    fact_ids = fact_ids[: int(N_FACT * 1.15)]  # запас на null/сбои
    pairs = [(e["src"], e["dst"]) for e in edges
             if len(notes[e["src"]]) >= 400 and len(notes[e["dst"]]) >= 400]
    rnd.shuffle(pairs)
    pairs = pairs[: int(N_MH * 1.15)]
    jobs = []
    for b in range(0, len(fact_ids), FACT_PER_CALL):
        if f"F{b // FACT_PER_CALL}" not in done:
            jobs.append((fact_job, b // FACT_PER_CALL, fact_ids[b:b + FACT_PER_CALL]))
    for b in range(0, len(pairs), MH_PER_CALL):
        if f"M{b // MH_PER_CALL}" not in done:
            jobs.append((mh_job, b // MH_PER_CALL, pairs[b:b + MH_PER_CALL]))
    with ThreadPoolExecutor(int(os.environ.get("GEN_THREADS", 4))) as ex:  # по одной на рельсу, квоты не душим
        list(ex.map(lambda j: j[0](j[1], j[2], notes), jobs))
    rows = [json.loads(l) for l in OUT.read_text().splitlines() if l.strip()]
    ok = [r for r in rows if r.get("q")]
    print(json.dumps({g: sum(1 for r in ok if r["group"] == g) for g in ("fact", "multihop", "structural")}
                     | {"failed_batches": sum(1 for r in rows if r.get("failed"))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
