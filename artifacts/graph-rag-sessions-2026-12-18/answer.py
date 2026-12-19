#!/usr/bin/env python3
"""answer.py: модели-ответчики отвечают по ЗАМОРОЖЕННЫМ контекстам плеч, судья другой семьи ставит оценку.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-18 (стенд сессий: плечи A12/H12, состав и запасной судья по живому пингу)

Зачем отдельно от поиска: поиск считается кодом на всех 1000 вопросах (score.py), а ответы моделей
дороги, поэтому идут на стратифицированной выборке SAMPLE вопросов по плечам ARMS. Все модели
видят байт-в-байт один и тот же контекст плеча, значит разница ответов = разница модели и плеча.

Пачка: BATCH вопросов с контекстами в одном промпте, ответ JSON-массивом {i, answer}.
Судья: JUDGE_RAIL (свой ответчик судится запасным судьёй другой семьи), пачками, вердикт
correct / wrong / dont_know. «Не знаю» отдельно от «неверно»: тихо неверное хуже честного отказа.
Выход: answers/<rail>__<arm>.jsonl и answers/judged.jsonl (дописываются, перезапуск продолжает).
Чего НЕ делает: не ищет и не меняет контексты; не платит за API (только подписки через llm_ask.py).
"""
import json
import os, random, re, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LLM = Path.home() / ".claude" / "scripts" / "llm_ask.py"
ANS = HERE / "answers"
ARMS = ["A", "B", "G", "D", "A12", "H12"]  # 18.12 стенд сессий: A12/H12 = боевой бюджет 12 заметок (arm_h.py)
SAMPLE = {"fact": 70, "multihop": 70, "structural": 60}
BATCH = 8
SEED = 20261208
FAMILY = {"claude:opus": "anthropic", "claude:haiku": "anthropic", "cursor:grok-4.7-medium": "xai",
          "cursor:composer-2.5": "cursor", "claude": "anthropic", "codex": "openai", "gemini": "google", "agy": "google", "glm": "zhipu",
          "grok": "xai", "mistral": "mistral", "muse": "meta", "mayak": "?", "omniroute": "?"}
JUDGE_RAIL, JUDGE_ALT = os.environ.get("JUDGE_RAIL", "gemini"), os.environ.get("JUDGE_ALT", "cursor:grok-4.7-medium")  # 18.12: codex в лимите; glm-судья терял 88% пачек (4449 из ~5000)
# 9 моделей, 6 семей (живой пинг 08.12 23:05 PST): grok CLI, mistral и muse на Студии мертвы
# 18.12 живой пинг: claude и codex упёрлись в недельный лимит, mistral без vibe CLI -> 5 моделей, 4 семьи
ROSTER = ["gemini", "agy", "glm", "cursor:grok-4.7-medium", "cursor:composer-2.5"]
LOCK = threading.Lock()


# пустая папка ВНЕ проекта (круг 7: внутри HERE модель доставала ../questions.jsonl с эталонами);
# все CLI-ответчики и судьи стартуют в ней, путь к стенду в промпт не попадает
EMPTY = Path(__import__("tempfile").gettempdir()) / "sessions-graph-bench-empty-cwd"


def call(rail, prompt, timeout=300):
    """Один вызов подписки; '' при сбое или таймауте (пачка тогда помечается failed и перезапускается).

    rail вида:
      claude:<opus|haiku>   CLI claude -p (подписка Max), без MCP
      cursor:<model>        cursor-agent -p (в недельном лимите Cursor только grok-4.7-* и composer-*;
                            другие модели Cursor просят кредиты = деньги, их сюда не ставим)
      иное                  рельса llm_ask.py (claude=sonnet, codex=gpt-6.2-sol, gemini, agy, glm)
    """
    # три двери в одну функцию: тип рельсы по префиксу имени, таймаут = пачка помечается failed
    try:
        if rail.startswith("claude:"):
            env = {k: v for k, v in __import__("os").environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
            EMPTY.mkdir(exist_ok=True)
            # --tools "" и пустая папка: модель не может прочитать questions.jsonl с эталонами (панель 08.12, круг 6)
            r = subprocess.run(["claude", "-p", "--model", rail.split(":", 1)[1], "--strict-mcp-config",
                                "--tools", "", "--output-format", "text"], input=prompt, capture_output=True,
                               text=True, timeout=timeout, env=env, cwd=EMPTY)
        elif rail.startswith("cursor:"):
            EMPTY.mkdir(exist_ok=True)
            r = subprocess.run(["cursor-agent", "-p", "--trust", "--mode", "ask", "--model", rail.split(":", 1)[1],
                                "--output-format", "text", prompt], capture_output=True, text=True,
                               timeout=timeout, cwd=EMPTY)
        else:
            EMPTY.mkdir(exist_ok=True)
            r = subprocess.run([sys.executable, str(LLM), "--rails", rail, "--mode", "first", "--timeout",
                                str(timeout), "--no-principles", "-"], input=prompt, capture_output=True, text=True,
                               timeout=timeout + 60, cwd=EMPTY)  # CLI-агенты стартуют в пустой папке
    except (subprocess.TimeoutExpired, OSError):  # нет CLI на PATH = сбой рельсы, а не падение всего прогона (круг 8)
        return ""
    return r.stdout if r.returncode == 0 else ""


def arrays(text):
    """Все JSON-массивы объектов в ответе модели, слева направо (raw_decode с каждой '[').

    Модель может процитировать шаблон в рассуждениях до ответа, поэтому решение принимает
    pick(): берёт ПОСЛЕДНИЙ массив, прошедший строгую схему (панель 08.12, круг 6)."""
    dec, out = json.JSONDecoder(), []
    for i, ch in enumerate(text or ""):
        if ch != "[":
            continue
        try:
            v, _ = dec.raw_decode(text[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(v, list) and v and isinstance(v[0], dict):
            out.append(v)
    return out


def arr(text):
    """Последний JSON-массив объектов из ответа или None (совместимость со старыми тестами)."""
    a = arrays(text)
    return a[-1] if a else None


def pick(text, n, key, ok):
    """Последний массив ответа, прошедший strict_map(n, key, ok); None, если такого нет."""
    for a in reversed(arrays(text)):
        m = strict_map(a, n, key, ok)
        if m is not None:
            return m
    return None


def append_rows(path, rows):
    """Дописать строки JSONL; если файл оборван без перевода строки, сначала закрыть строку,
    иначе новая запись склеится с обрывком и пропадёт (панель 08.12, круг 6)."""
    with LOCK:
        if path.exists() and path.stat().st_size:
            with path.open("rb") as f:
                f.seek(-1, 2)
                tail = f.read(1)
            if tail != b"\n":
                with path.open("a", encoding="utf-8") as f:
                    f.write("\n")
        with path.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def strict_map(items, n, key, ok):
    """Строгая схема пачки: ровно индексы 0..n-1, каждый ОДИН раз, i строго int (не bool), значение
    поля key проходит ok(v). Иначе None и пачка целиком на повтор (панель 08.12, круги 2-5).
    Общая для ответчика и судьи: одна проверка вместо двух копий."""
    out = {}  # проверка «индекс уже был» избыточна при n элементах (дубль = пропуск индекса), оставлена как явная
    for x in items or []:
        if not isinstance(x, dict) or type(x.get("i")) is not int or x["i"] in out or not ok(x.get(key)):
            return None
        out[x["i"]] = x[key]
    return out if set(out) == set(range(n)) else None


def read_jsonl(p):
    """Строки JSONL; оборванная при сбое записи строка (в т.ч. посреди UTF-8 буквы) пропускается."""
    rows = []
    for raw in p.read_bytes().splitlines():
        try:
            rows.append(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError):
            print(f"answer.py: битая строка пропущена в {p.name}", file=sys.stderr)
    return rows


def sample_questions():
    """Стратифицированная выборка вопросов (seed фиксирован), qid = порядковый номер как в bench_retrieve."""
    qs = [q for q in map(json.loads, filter(str.strip, (HERE / "questions.jsonl").read_text().splitlines()))
          if q.get("q")]
    for i, q in enumerate(qs):
        q.setdefault("qid", i)
    rnd, out = random.Random(SEED), []
    for g, n in SAMPLE.items():
        pool = [q for q in qs if q["group"] == g]
        rnd.shuffle(pool)
        out += pool[:n]
    return out


def ctx_of(arm):
    """Замороженные контексты плеча из runs/<arm>.jsonl: {qid: текст контекста}."""
    return {r["qid"]: r["ctx"] for r in map(json.loads, (HERE / "runs" / f"{arm}.jsonl").read_text().splitlines())}


def ctx_sha(text):
    """Короткий отпечаток контекста (sha256, 16 знаков): привязывает ответ к байтам, по которым он дан."""
    return __import__("hashlib").sha256(text.encode("utf-8")).hexdigest()[:16]


def in_sha(question, context):
    """Отпечаток ВХОДА ответчика: текст вопроса + контекст. Правка любого из них = ответ перезапрашивается (круг 13)."""
    return ctx_sha(f"{question}\x00{context}")


def ans_sha(row):
    """Отпечаток ответа: текст ответа + отпечаток его контекста (вердикт относится ровно к нему)."""
    return ctx_sha(f"{row.get('answer', '')}\x00{row.get('ctx_sha', '')}")


def verdict_key(row, gold):
    """Ключ вердикта: ответ + его контекст + эталон. Любая их правка = новый ключ = пересуд (круг 12).
    Им пользуются и judge_all (что уже осуждено), и score_answers.py (какой вердикт к какому ответу)."""
    return ctx_sha(f"{ans_sha(row)}\x00{gold}")


def answer_job(rail, arm, qs, ctx):
    """Все пачки одного (модель, плечо); готовые пачки пропускаются."""
    out = ANS / f"{rail}__{arm}.jsonl"
    # продолжение после обрыва: удачные пачки пропускаем, сбойные (failed) пересылаем заново
    qtext = {q["qid"]: q["q"] for q in qs}
    ok_qids = {}  # batch -> множество qid с удачным ответом; пачка готова, только если ответили ВСЕ её вопросы
    if out.exists():
        for r in read_jsonl(out):
            # ответ годен, только если отпечаток его контекста равен текущему (круг 9: пересчёт поиска
            # между запусками иначе оставил бы старые ответы к новым контекстам)
            if not r.get("failed") and r.get("ctx_sha") == in_sha(qtext.get(r.get("qid"), ""), ctx.get(r.get("qid"), "")):
                ok_qids.setdefault(r["batch"], set()).add(r["qid"])
    for b in range(0, len(qs), BATCH):
        part = qs[b:b + BATCH]
        if ok_qids.get(b, set()) >= {q["qid"] for q in part}:
            continue
        body = "\n\n".join(f"### ВОПРОС {i}: {q['q']}\nКОНТЕКСТ:\n{ctx[q['qid']]}" for i, q in enumerate(part))
        prompt = ("Ответь на каждый вопрос ТОЛЬКО по его контексту (заметки в квадратных скобках = их id). "
                  "Если в контексте ответа нет, ответь ровно \"не знаю\". Для вопросов «какие заметки ссылаются» "
                  "перечисли id заметок из контекста. Коротко, до 40 слов. "
                  "Верни ТОЛЬКО JSON-массив [{\"i\":0,\"answer\":\"...\"}].\n\n" + body)
        # строгая схема: индексы 0..n-1 по одному разу, ответ непустая строка (null/None/дубли = повтор пачки)
        # "..." = эхо шаблона из промпта, не ответ (круг 7)
        got = pick(call(rail, prompt), len(part), "answer",
                   lambda v: isinstance(v, str) and v.strip() and v.strip() != "...")
        # ровно индексы 0..n-1 и непустой текст, иначе вся пачка на повтор: нумерация с 1 сдвинула бы
        # ответы на чужие qid (панель 08.12, круг 2), а null попал бы в статистику как «не знаю»
        if got is None:
            rows = [{"batch": b, "rail": rail, "arm": arm, "failed": True}]
        else:
            rows = [{"batch": b, "qid": q["qid"], "rail": rail, "arm": arm, "answer": got[i],
                     "ctx_sha": in_sha(q["q"], ctx[q["qid"]])} for i, q in enumerate(part)]
        append_rows(out, rows)


def judge_all(qs):
    """Судья по всем ответам без вердикта: correct / wrong / dont_know против эталона a."""
    by_q = {q["qid"]: q for q in qs}
    # судим только ответы без вердикта; свою семью судья не судит (тогда запасной судья)
    jf = ANS / "judged.jsonl"
    seen = set()
    if jf.exists():
        # вердикт привязан к КОНКРЕТНОМУ ответу (ans_sha): новый ответ того же qid судится заново (круг 10)
        seen = {(r["rail"], r["arm"], r["qid"], r.get("vkey")) for r in read_jsonl(jf)}
    # один ответ на (рельса, плечо, qid): при повторе пачки берётся ПОСЛЕДНИЙ, дубль судье не уходит (панель 08.12, круг 4)
    latest = {}
    for p in sorted(ANS.glob("*__*.jsonl")):
        for r in read_jsonl(p):
            if r.get("failed") or r.get("qid") not in by_q:
                continue
            latest[(r["rail"], r["arm"], r["qid"])] = r
    # судим только ЦЕЛЫЕ пачки: у каждого qid пачки есть ответ; иначе старый ответ недописанной пачки
    # попал бы в judged и заблокировал пересуд нового (круг 7)
    batch_of = {q["qid"]: i // BATCH for i, q in enumerate(qs)}
    members = {}
    for q in qs:
        members.setdefault(batch_of[q["qid"]], set()).add(q["qid"])
    have = {}
    for (rail, arm, qid) in latest:
        have.setdefault((rail, arm, batch_of[qid]), set()).add(qid)
    todo = [r for k, r in latest.items()
            if k + (verdict_key(r, by_q[k[2]].get("a", "")),) not in seen and have[(k[0], k[1], batch_of[k[2]])] >= members[batch_of[k[2]]]]
    # пачки судьи режутся ВНУТРИ одной семьи ответчика: судья никогда не судит свою семью (панель 08.12)
    batches = []
    for fam in sorted({FAMILY.get(r["rail"], "?") for r in todo}):
        rows_f = [r for r in todo if FAMILY.get(r["rail"], "?") == fam]
        batches += [rows_f[i:i + 15] for i in range(0, len(rows_f), 15)]
    lost = 0  # ответы без принятого вердикта в этом прогоне: печатаются в конце, тихо не теряются

    def one(part):
        """Одна пачка судьи; число ответов без вердикта (0 = пачка записана). updated: 2026-12-18:
        судья идёт в JUDGE_THREADS нитей, последовательно 300 пачек шли бы ~2,5 ч."""
        fam = FAMILY.get(part[0]["rail"], "?")
        judge = JUDGE_ALT if fam == FAMILY[JUDGE_RAIL] else JUDGE_RAIL
        body = "\n\n".join(f"### {i}\nВОПРОС: {by_q[r['qid']]['q']}\nЭТАЛОН: {by_q[r['qid']].get('a','')}\n"
                           f"ОТВЕТ: {r['answer']}" for i, r in enumerate(part))
        prompt = ("Ты слепой судья. Для каждого пункта сравни ОТВЕТ с ЭТАЛОНОМ по смыслу. verdict: "
                  "\"correct\" (суть эталона есть, нет противоречий; для списка заметок названы ВСЕ из эталона), "
                  "\"dont_know\" (ответ отказ/не знаю/пусто), иначе \"wrong\". Верни ТОЛЬКО JSON-массив "
                  "[{\"i\":0,\"verdict\":\"...\"}].\n\n" + body)
        # строгая схема судьи: индексы 0..n-1 по разу, вердикт строго из белого списка; иначе пачка не пишется
        v = pick(call(judge, prompt), len(part), "verdict", lambda x: x in ("correct", "wrong", "dont_know"))
        if v is None:
            return len(part)
        append_rows(jf, [{"rail": r["rail"], "arm": r["arm"], "qid": r["qid"], "group": by_q[r["qid"]]["group"],
                          "verdict": v[i], "judge": judge,
                          "vkey": verdict_key(r, by_q[r["qid"]].get("a", ""))} for i, r in enumerate(part)])
        return 0

    import os
    with ThreadPoolExecutor(int(os.environ.get("JUDGE_THREADS", "6"))) as ex:
        lost = sum(ex.map(one, batches))
    if lost:
        print(f"answer.py: судья не дал валидной пачки для {lost} ответов, повтор при следующем запуске",
              file=sys.stderr)


def runs_version():
    """Отпечаток всех входов этапа ответов: контексты плеч ARMS (runs/<arm>.jsonl) + вопросы и эталоны выборки.

    Ответы и вердикты живут в answers/<версия>/: пересчёт поиска даёт НОВУЮ папку, поэтому старые
    ответы и вердикты физически не смешиваются с новыми контекстами (круг 11 панели, весь класс сразу)."""
    import hashlib
    h = hashlib.sha256()
    for a in ARMS:
        h.update(a.encode() + b"\x00" + (HERE / "runs" / f"{a}.jsonl").read_bytes())
    # вопросы и эталоны выборки тоже входят в версию: правка текста вопроса или эталона = новая папка,
    # старые ответы и вердикты к ней не относятся (круг 14, класс «вход поменялся» закрыт целиком)
    h.update(json.dumps([[q["qid"], q["q"], q.get("a", ""), q.get("group", "")] for q in sample_questions()],
                        ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()[:12]


def main(rails):
    """Ответы всех рельс по всем плечам (по нити на рельсу), затем судья по всему, что без вердикта."""
    global ANS
    ANS = HERE / "answers" / runs_version()
    ANS.mkdir(parents=True, exist_ok=True)
    (HERE / "answers" / "CURRENT").write_text(ANS.name + "\n")  # какую версию читает score_answers.py
    qs = sample_questions()
    ctxs = {a: ctx_of(a) for a in ARMS}
    # одна нить на рельсу: плечи одной модели идут подряд, квоту каждой подписки не душим
    if os.environ.get("JUDGE_ONLY") != "1":  # JUDGE_ONLY=1: только досудить готовые ответы, без новых вызовов ответчиков
        with ThreadPoolExecutor(len(rails)) as ex:
            list(ex.map(lambda r: [answer_job(r, a, qs, ctxs[a]) for a in ARMS], rails))
    judge_all(qs)


if __name__ == "__main__":
    main(sys.argv[1].split(",") if len(sys.argv) > 1 else ROSTER)
