"""Эвал качества ОТВЕТОВ агента: только поиск (A) против поиска + граф ссылок (B), много моделей и уровней рассуждения.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08 · сессия S81337
Задача: corr_id voice001:-5275713242:xcbf1aeaa36b551, приказ Антона «качество ответов агента с графом, минимум 10 моделей
на разных effort». Прошлый замер (graph_vs_search.py) мерил только «нашёл ли поиск заметку», не ответ модели.

Три семейства вопросов, правильный ответ считает КОД, судьи-LLM нет:
  R1 «кто ссылается»: 4 варианта, ровно один ссылается на заметку X (правда из графа).
  R2 «мост»: назвать заметку, связанную ссылкой и с A, и с B (A и B напрямую не связаны; правда = множество общих соседей).
  F  «факт»: вопрос с пропуском из золотого набора хаба; ответ = пропущенное слово/число (вхождение после нормализации).
Контекст режима A: выдача живого поиска Студии (top-5, фрагменты). Режим B: то же + блок графа
(R1: соседи X; R2: соседи A и соседи B; F: соседи двух первых находок с фрагментами).

Шаги: `build` -> questions.json (seed 20261208, сохраняется, чтобы все модели видели одно и то же);
`run --model <ключ>` -> raw/<ключ>-<A|B>-<пачка>.txt; `score` -> agent_eval_result.json + таблица.
Чего НЕ делает: не трогает волт и граф (граф открыт read_only), не судит стиль ответа, не мерит скорость моделей.
Ограничение честно: R1/R2 в режиме B почти справочные (граф даёт список), они мерят, умеет ли модель
пользоваться выдачей инструмента; F мерит, мешает ли граф на точечных фактах.
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
STORE = os.path.expanduser("~/Library/Application Support/vault-graph/store-mcp")
VAULT = os.path.realpath(os.path.expanduser("~/Obsidian/Anton-Knowledge"))
API = "http://127.0.0.1:8770/api?q="
QFILE = os.path.join(HERE, "agent_eval_questions.json")  # v2 (после утечки v1)
RAW = os.path.join(HERE, "agent_eval_raw")
GOLD = os.path.join(HERE, "goldset-hub-20261208.jsonl")
SEED = 20261208
N_R1, N_R2, N_F = 15, 15, 20
BATCH = 25  # вопросов в одном промпте

# 11 конфигураций = 6 семей вендоров, разные уровни рассуждения. kind: как звать CLI.
MODELS = {
    "claude-haiku-low":    ("claude", "claude-haiku-5-5", "low"),
    "claude-sonnet-med":   ("claude", "claude-sonnet-5-5", "medium"),
    "claude-opus-high":    ("claude", "claude-opus-5-5", "high"),
    "gpt6.2-sol-low":      ("codex", "gpt-6.2-sol", "low"),
    "gpt6.2-sol-high":     ("codex", "gpt-6.2-sol", "high"),
    "grok4.7-low":         ("cursor", "grok-4.7-low", ""),
    "grok4.7-high":        ("cursor", "grok-4.7-high", ""),
    "composer2.5":         ("cursor", "composer-2.5", ""),
    "grok4.7-medium":      ("cursor", "grok-4.7-medium", ""),  # Codex 5.3 в Cursor вне недельного лимита (08.12)
    "gpt6.2-sol-medium":   ("codex", "gpt-6.2-sol", "medium"),
    "glm":                 ("llm_ask", "glm", ""),
    "gemini-agy":          ("llm_ask", "agy", ""),
}


def graph():
    """Граф ссылок только для чтения (тот же store, что у MCP vault-graph)."""
    import relate
    return relate.Database(STORE, read_only=True)


def search(q, k=5):
    """Живой поиск Студии: [(id без .md от корня волта, заголовок, фрагмент<=260)]; ошибка сети = пустой список."""
    try:
        with urllib.request.urlopen(API + urllib.parse.quote(q[:300]), timeout=120) as r:
            hits = json.load(r).get("hits", [])
    except Exception:
        return []
    out = []
    for h in hits[:k]:
        p = h.get("path", "")
        # Путь в выдаче бывает и через ~/Obsidian, и через realpath: оба приводим к id «папка/имя» как в графе,
        # иначе варианты R1 отличались бы форматом и выдавали правильный ответ.
        for base in (VAULT, os.path.expanduser("~/Obsidian/Anton-Knowledge")):
            if p.startswith(base + "/"):
                p = os.path.relpath(p, base)
                break
        rid = p[:-3] if p.endswith(".md") else p
        out.append((rid, h.get("title", "")[:120], re.sub(r"\s+", " ", h.get("snippet", ""))[:260]))
    return out


def neighbors(db, nid, limit=30):
    """Соседи заметки в обе стороны (только свои заметки, не внешние цели), по алфавиту."""
    r = db.execute("MATCH (a:Note {id:$i})-[:LINKS]-(m:Note) WHERE NOT m.ext RETURN DISTINCT m.id AS id ORDER BY id LIMIT $l",
                   {"i": nid, "l": limit})
    return [x["id"] for x in r.data]


def head_text(nid, n=200):
    """Первые n символов заметки без frontmatter (для фрагментов соседей в F-режиме B)."""
    try:
        t = open(os.path.join(VAULT, nid + ".md"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    t = re.sub(r"^---\n.*?\n---\n", "", t, flags=re.S)
    return re.sub(r"\s+", " ", t)[:n]


def title(nid):
    """Человеческое имя заметки = имя файла (так её видит и агент, и Obsidian)."""
    return nid.rsplit("/", 1)[-1]


def build():
    """Собирает вопросы и оба контекста; пишет QFILE. Детерминировано seed, только чтение."""
    rnd = random.Random(SEED)
    db = graph()
    own = [x["id"] for x in db.execute(
        "MATCH (n:Note) WHERE NOT n.ext AND (n.dir='03-Insights' OR n.dir='06-Concepts' OR n.dir='02-Decisions') "
        "RETURN n.id AS id ORDER BY id").data]
    rnd.shuffle(own)
    qs = []
    # R1: у X от 2 до 25 входящих; один правильный источник + 3 заметки, которые на X не ссылаются.
    for x in own:
        if sum(q["fam"] == "R1" for q in qs) >= N_R1:
            break
        inc = [r["id"] for r in db.execute("MATCH (m:Note)-[:LINKS]->(:Note {id:$i}) WHERE NOT m.ext RETURN DISTINCT m.id AS id",
                                           {"i": x}).data]
        if not 2 <= len(inc) <= 25:
            continue
        good = rnd.choice(sorted(inc))
        # v3: неправильные варианты = заметки НА ТУ ЖЕ ТЕМУ (места 6-15 поиска по X), без ссылки на X; модель видит
        # только top-5. v1 брал их из показанной выдачи (ответ = «кого нет в выдаче»), v2 брал случайные из папки
        # (ответ = «кто по теме»). Оба давали 14/15 без графа и мерили не то (08.12).
        known = ("03-Insights/", "06-Concepts/", "02-Decisions/", "04-Projects/")  # только папки, чьи ссылки граф прочёл
        topical = [h[0] for h in search(title(x), 20)[5:] if h[0].startswith(known) and h[0] not in inc and h[0] != x and h[0] != good]
        bad = topical[:3]
        while len(bad) < 3:  # тем мало: добор случайными
            c = rnd.choice(own)
            if c not in inc and c != x and c not in bad and c != good:
                bad.append(c)
        opts = bad + [good]
        rnd.shuffle(opts)
        letter = "ABCD"[opts.index(good)]
        ctxA = search(title(x))
        qs.append({"id": f"R1-{len(qs)}", "fam": "R1", "truth": [letter],
                   "q": f"Какая из заметок ссылается (содержит [[ссылку]]) на заметку «{x}»? Варианты: "
                        + "; ".join(f"{'ABCD'[i]}) {o}" for i, o in enumerate(opts)) + ". Ответ: одна буква.",
                   "A": ctxA, "B_graph": {f"соседи {x}": neighbors(db, x)}})
    # R2: A и B без прямой связи, но с общими соседями (1..10).
    tries = 0
    while sum(q["fam"] == "R2" for q in qs) < N_R2 and tries < 5000:
        tries += 1
        a = rnd.choice(own)
        na = neighbors(db, a, 200)
        if not 2 <= len(na) <= 40:
            continue
        mid = rnd.choice(na)
        nm = [z for z in neighbors(db, mid, 200) if z != a and z not in na and z.split("/")[0] in ("03-Insights", "06-Concepts", "02-Decisions")]
        if not nm:
            continue
        b = rnd.choice(nm)
        nb = neighbors(db, b, 200)
        common = sorted(set(na) & set(nb))
        if not 1 <= len(common) <= 10 or len(nb) > 40:
            continue
        qs.append({"id": f"R2-{len(qs)}", "fam": "R2", "truth": common,
                   "q": f"Назови одну заметку (путь как в выдаче), которая связана [[ссылкой]] и с «{a}», и с «{b}».",
                   "A": search(title(a), 3) + search(title(b), 3),
                   "B_graph": {f"соседи {a}": na, f"соседи {b}": nb}})
    # F: факты золотого набора, только слои без личных переписок.
    gold = [json.loads(l) for l in open(GOLD, encoding="utf-8")]
    gold = [g for g in gold if g.get("layer") in ("03-Insights", "06-Concepts", "00-System") and len(g.get("atom", "")) >= 3]
    rnd.shuffle(gold)
    for g in gold[:N_F]:
        ctxA = search(g["query"])
        extra = {}
        for rid, _t, _s in ctxA[:2]:
            for nb in neighbors(db, rid, 200)[:3]:
                extra[nb] = head_text(nb)
        qs.append({"id": f"F-{len(qs)}", "fam": "F", "truth": [g["atom"]],
                   "q": f"Заполни пропуск ___ одним словом/числом/фразой: {g['query']}",
                   "A": ctxA, "B_graph": {"соседи первых двух находок (по ссылкам)": [f"{k}: {v}" for k, v in extra.items()]}})
    json.dump(qs, open(QFILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    from collections import Counter
    print("questions", len(qs), dict(Counter(q["fam"] for q in qs)))


def prompt(batch, mode):
    """Текст промпта пачки: инструкция + для каждого вопроса контекст режима + вопрос. Ответ строго JSON."""
    head = ("Ты агент над базой заметок. Отвечай ТОЛЬКО по данному контексту, без инструментов и без файлов. "
            "Верни ровно один JSON-объект {\"<id вопроса>\": \"<ответ>\"} для всех вопросов, без пояснений. "
            "Не знаешь: \"?\".\n\n")
    parts = []
    for q in batch:
        ctx = "Поиск:\n" + "\n".join(f"- {r} | {t} | {s}" for r, t, s in q["A"])
        if mode == "B":
            ctx += "\nГраф ссылок:\n" + "\n".join(f"- {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in q["B_graph"].items())
        parts.append(f"### {q['id']}\n{ctx}\nВопрос: {q['q']}")
    # Префиксы токенов (в заметках встречается «sk-ant-oat…» как пример) маскируем: защита llm_ask режет такие промпты.
    return re.sub(r"(sk-ant-|sk-proj-|ghp_|xox[bp]-)[A-Za-z0-9_\-]*", r"\1[redacted]", head + "\n\n".join(parts))


def call(key, text, timeout=900):
    """Один вызов модели по подписке; возвращает сырой stdout. Пустая папка = агент не видит наш проект."""
    kind, model, effort = MODELS[key]
    cwd = tempfile.mkdtemp(prefix="agent-eval-")
    if kind == "claude":
        cmd = ["claude", "-p", "--model", model, "--effort", effort, "--tools", "",
               "--system-prompt", "Ты отвечаешь строго JSON по данному контексту."]
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    elif kind == "codex":
        cmd = ["codex", "exec", "--skip-git-repo-check", "-s", "read-only", "-m", model,
               "-c", f"model_reasoning_effort={effort}", "-"]
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    elif kind == "cursor":
        cmd = ["cursor-agent", "-p", "--plan", "--trust", "--model", model, "--output-format", "text", text]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    else:
        cmd = [sys.executable, os.path.expanduser("~/.claude/scripts/llm_ask.py"), "--rails", model, "--no-principles",
               "--timeout", str(timeout - 30), "-"]
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                           env={**os.environ, "LLM_ASK_SUB_ONLY": "1"})
    return r.stdout + ("\n[stderr]\n" + r.stderr[-800:] if r.returncode else "")


def run(key):
    """Все пачки модели в режимах A и B; уже готовые файлы не повторяет (дозапуск после сбоя)."""
    qs = json.load(open(QFILE, encoding="utf-8"))
    os.makedirs(RAW, exist_ok=True)
    for mode in ("A", "B"):
        for i in range(0, len(qs), BATCH):
            f = os.path.join(RAW, f"{key}-{mode}-{i // BATCH}.txt")
            want = {q["id"] for q in qs[i:i + BATCH]}
            # Пачка готова, только если в ней есть ответы на ВСЕ её вопросы; один уцелевший ключ не в счёт (панель Codex 09.12).
            if os.path.exists(f) and want <= set(parse(open(f, encoding="utf-8").read())):
                continue
            t = time.time()
            try:
                out = call(key, prompt(qs[i:i + BATCH], mode))
            except subprocess.TimeoutExpired:
                out = "[timeout]"
            open(f, "w", encoding="utf-8").write(out)
            print(key, mode, i // BATCH, f"{time.time() - t:.0f}s", "parsed" if parse(out) else "NO-JSON", flush=True)


def _answers(d):
    """Строковые ответы с ключами вопросов из объекта и вложенных в него объектов; внешний ключ важнее вложенного."""
    got = {}
    for v in d.values():
        if isinstance(v, dict):
            got.update(_answers(v))
    # Числа тоже ответ (F «294» модель может отдать как 294); bool не число-ответ.
    got.update({k: str(v) for k, v in d.items() if re.match(r"^(R1|R2|F)-\d+$", str(k))
                and isinstance(v, (str, int, float)) and not isinstance(v, bool)})
    return got


def parse(out):
    """Ответы из последнего верхнего JSON-объекта, где они есть; нет = {}.

    updated: 2026-12-09. JSONDecoder.raw_decode с каждой «{» верхнего уровня: объект целиком, даже если в строках
    есть фигурные скобки (старая регулярка {[^{}]*} теряла такой пакет). Внутри объекта вложенные объекты
    сплющиваются, и обёртка {"result": {...}} не теряет ответы, а соседний ответ не стирается (панель Codex 09.12).
    Черновик и затем итог: побеждает итог целиком.
    """
    dec, found, i = json.JSONDecoder(), {}, out.find("{")
    while i != -1:
        try:
            d, end = dec.raw_decode(out, i)
        except ValueError:
            i = out.find("{", i + 1)
            continue
        got = _answers(d) if isinstance(d, dict) else {}
        if got:
            found = got
        i = out.find("{", end)  # следующий верхний объект: вложенные уже разобраны в _answers
    return found


def segs(s):
    """Путь как список нормализованных сегментов, без .md и пустых частей: «03-Insights/Foo.md» -> ["03insights", "foo"]."""
    s = str(s).strip().replace("\\", "/")
    s = s[:-3] if s.lower().endswith(".md") else s
    return [x for x in (norm(p) for p in s.split("/")) if x]


def words(s):
    """Слова и числа в нижнем регистре: «$1,250» -> ["1250"], «37,5» -> ["37.5"], «Северный-мост» -> ["северный", "мост"].

    Снимается только группировка тысяч (запятая или пробел перед ровно тремя цифрами); десятичная запятая
    становится точкой, и «1.25» не равно «125» (финальная панель Codex, 09.12).
    """
    s = re.sub(r"(?<=\d)[,\s](?=\d{3}(?!\d))", "", str(s).lower())
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)
    return re.findall(r"\w+(?:\.\d+)?", s.replace("_", " "))  # «dr26» одно слово: префикс ID не отбрасывается


def _run(small, big):
    """True, если список small идёт подряд внутри big."""
    n = len(small)
    return any(big[i:i + n] == small for i in range(len(big) - n + 1))


def norm(s):
    """Нормализация для сравнения: нижний регистр, без пробелов и пунктуации, без .md."""
    s = str(s).lower().strip()
    s = re.sub(r"\.md$", "", s)
    return re.sub(r"[\s\W_]+", "", s)


def correct(q, ans):
    """Правило зачёта по семейству. R1: буква. R2: ответ совпал с общим соседом (по полному пути или имени файла).
    F: нормализованный пропуск содержится в ответе (или ответ в пропуске при длине >=3)."""
    if ans is None or str(ans).strip() in ("", "?"):
        return False
    if q["fam"] == "R1":
        # Строго одна буква варианта, можно со скобкой; «Ambiguous» или «Answer: B» не засчитываются по первой букве
        # (панель Claude 09.12). Кириллические А/В/С приводим к латинским: модели их путают.
        s = str(ans).strip().upper().translate(str.maketrans("АВСД", "ABCD"))
        return re.fullmatch(r"[ABCD]\)?", s) is not None and s[0] == q["truth"][0]
    if q["fam"] == "R2":
        # Сравнение по целым сегментам пути: ответ = верный путь или его хвост из целых папок (в том числе одно имя
        # файла). norm() стирает «/», поэтому каждый сегмент нормализуем отдельно; иначе «rea/lalpha» совпадало
        # с «real/alpha», а «Insights/foo» никогда не совпадало (финальная панель Codex и Gemini, 09.12).
        a = segs(ans)
        return bool(a) and any(segs(t)[-len(a):] == a for t in q["truth"])
    # Целые слова и числа, а не обрывки строки: «1294» не равно «294», «the» не равно «other» (панели Claude и Codex,
    # 09.12). Пропуск засчитан, если его слова идут подряд в ответе; ответ короче пропуска засчитан, только если его
    # слова идут подряд в пропуске и покрывают не меньше половины его знаков.
    a, t = words(ans), words(q["truth"][0])
    if not t:
        return False
    if _run(t, a):
        return True
    return bool(a) and _run(a, t) and sum(map(len, a)) >= max(3, sum(map(len, t)) / 2)


def score():
    """Считает точность по модели x режиму x семейству и пишет agent_eval_result.json.

    updated: 2026-12-09. Сравнение A против B идёт только по вопросам, где у конфигурации есть оба ответа
    (пропавший пакет не считается ошибкой модели; панель Codex по статье). Статистика: знаковый тест ПО ВОПРОСАМ
    (на скольких вопросах с графом верно ответило больше конфигураций, чем без, и наоборот), потому что пары
    «конфигурация x вопрос» не независимы: одни и те же вопросы у всех. Сумма пар печатается как описание, не как тест.
    """
    from math import comb
    qs = json.load(open(QFILE, encoding="utf-8"))
    res, pairs, per_q = {}, {}, {}
    for key in MODELS:
        row = {}
        ans = {"A": {}, "B": {}}
        for mode in ("A", "B"):
            for i in range(0, len(qs), BATCH):
                f = os.path.join(RAW, f"{key}-{mode}-{i // BATCH}.txt")
                if os.path.exists(f):
                    ids = {q["id"] for q in qs[i:i + BATCH]}
                    # Только ответы на вопросы ЭТОЙ пачки: чужой ключ из соседней пачки не затирает ответ (панель Codex 09.12).
                    ans[mode].update({k: v for k, v in parse(open(f, encoding="utf-8").read()).items() if k in ids})
        if not ans["A"] and not ans["B"]:
            continue
        for fam in ("R1", "R2", "F"):
            fq = [q for q in qs if q["fam"] == fam]
            both = [q for q in fq if q["id"] in ans["A"] and q["id"] in ans["B"]]
            named_wrong = {m: sum(1 for q in fq if str(ans[m].get(q["id"], "?")).strip() not in ("", "?")
                                  and not correct(q, ans[m].get(q["id"]))) for m in ("A", "B")}
            row[fam] = {"n": len(fq), "paired": len(both),
                        # Назван ответ (не «?»), но неверный: число «46 -> 0» в статье считается отсюда.
                        "named_wrong_A": named_wrong["A"], "named_wrong_B": named_wrong["B"],
                        "A": sum(correct(q, ans["A"].get(q["id"])) for q in fq),
                        "B": sum(correct(q, ans["B"].get(q["id"])) for q in fq),
                        "answered_A": sum(q["id"] in ans["A"] for q in fq), "answered_B": sum(q["id"] in ans["B"] for q in fq)}
            p = pairs.setdefault(fam, [0, 0])
            per_q.setdefault(fam, {})  # семейство есть в сводке и без пар: нули, а не дыра
            for q in both:
                x, y = correct(q, ans["A"][q["id"]]), correct(q, ans["B"][q["id"]])
                p[0] += y and not x  # граф помог
                p[1] += x and not y  # граф помешал
                d = per_q.setdefault(fam, {}).setdefault(q["id"], 0)
                per_q[fam][q["id"]] = d + int(y) - int(x)
        res[key] = row
    sign = {}
    for fam, dq in per_q.items():
        up, down = sum(v > 0 for v in dq.values()), sum(v < 0 for v in dq.values())
        n, k = up + down, min(up, down)
        sign[fam] = {"questions": len(dq), "more_right_with_graph": up, "fewer_right_with_graph": down,
                     "sign_test_p": (min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else None),
                     "answer_pairs_fixed": pairs[fam][0], "answer_pairs_broken": pairs[fam][1]}
    out = {"models": res, "per_question_sign_test": sign, "n_questions": len(qs), "seed": SEED}
    json.dump(out, open(os.path.join(HERE, "agent_eval_result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{'model':20} " + " ".join(f"{f}:A/B(n)".ljust(14) for f in ("R1", "R2", "F")))
    for key, row in res.items():
        print(f"{key:20} " + " ".join(f"{row[f]['A']}/{row[f]['B']}({row[f]['n']})".ljust(14) for f in ("R1", "R2", "F")))
    print("per-question sign test:", json.dumps(sign, ensure_ascii=False))
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "score"
    if cmd == "build":
        build()
    elif cmd == "run":
        run(sys.argv[2])
    else:
        score()
