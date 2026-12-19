#!/usr/bin/env python3
"""score_answers.py: сводка вердиктов судьи по (модель, плечо, группа) из answers/judged.jsonl.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-08
Печатает долю correct / wrong / dont_know и 95% бутстрап для correct; пишет results/answers.json.
Чего НЕ делает: не судит заново и не считает поиск (это score.py).
"""
import json, random
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def ci(v, rnd, B=2000):
    """95% бутстрап-интервал доли; пустой список даёт нули."""
    if not v:
        return (0.0, 0.0, 0.0)
    n = len(v)
    bs = sorted(sum(v[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return (sum(v) / n, bs[int(.025 * B)], bs[int(.975 * B)])


def cluster_ci(clusters, rnd, B=2000):
    """95% бутстрап доли correct с ресемплингом кластеров (вопросов); clusters = [[bool,...], ...]."""
    if not clusters:
        return (0.0, 0.0, 0.0)
    tot = lambda cs: sum(sum(c) for c in cs) / max(sum(len(c) for c in cs), 1)
    n = len(clusters)
    bs = sorted(tot([clusters[rnd.randrange(n)] for _ in range(n)]) for _ in range(B))
    return (tot(clusters), bs[int(.025 * B)], bs[int(.975 * B)])


def main():
    """Свести judged.jsonl в таблицу (модель, плечо, группа) и записать results/answers.json."""
    # каждая строка идёт и в свою группу, и в ALL, и в общий котёл ALL_MODELS
    # вердикт засчитывается, только если его vkey совпал с ключом ПОСЛЕДНЕГО ответа на (модель, плечо, qid)
    # и текущим эталоном; новый ответ без вердикта в сводку не идёт (n честно меньше), старый не голосует (круг 12)
    import answer as A
    ver_file = HERE / "answers" / "CURRENT"
    if not ver_file.exists():
        raise SystemExit("answers/CURRENT нет: answer.py ещё не запускался")
    d = HERE / "answers" / ver_file.read_text().strip()
    qs_now = A.sample_questions()
    gold = {q["qid"]: q.get("a", "") for q in qs_now}
    group_now = {q["qid"]: q["group"] for q in qs_now}  # группа из ТЕКУЩИХ вопросов, не из старого вердикта (круг 15)
    latest = {}
    for p in sorted(d.glob("*__*.jsonl")):
        for r in A.read_jsonl(p):
            if not r.get("failed") and r.get("qid") in gold:
                latest[(r["rail"], r["arm"], r["qid"])] = r
    want = {k: A.verdict_key(r, gold[k[2]]) for k, r in latest.items()}
    jf = d / "judged.jsonl"
    last = {}
    for r in (A.read_jsonl(jf) if jf.exists() else []):
        k = (r["rail"], r["arm"], r["qid"])
        if want.get(k) == r.get("vkey"):
            last[k] = dict(r, group=group_now[k[2]])
    rows = list(last.values())
    cell = defaultdict(list)
    for r in rows:
        for g in (r["group"], "ALL"):
            cell[(r["rail"], r["arm"], g)].append(r["verdict"])
            cell[("ALL_MODELS", r["arm"], g)].append(r["verdict"])
    rnd, out = random.Random(20261208), {}
    by_q = defaultdict(list)  # (arm, group) -> {qid: [вердикты всех моделей]} для кластерного бутстрапа
    for r in rows:
        for g in (r["group"], "ALL"):
            by_q[(r["arm"], g, r["qid"])].append(r["verdict"] == "correct")
    print(f"{'model':<24}{'arm':<4}{'group':<11}{'n':>5}  correct [95%]          wrong  dont_know")
    for k in sorted(cell):
        v = cell[k]
        if k[0] == "ALL_MODELS":
            # ответы 9 моделей на один вопрос зависимы: ресемплируем ВОПРОСЫ целиком (кластерный бутстрап)
            cl = [by_q[(k[1], k[2], q)] for (a_, g_, q) in by_q if a_ == k[1] and g_ == k[2]]
            c = cluster_ci(cl, rnd)
        else:
            c = ci([x == "correct" for x in v], rnd)
        w, d = sum(x == "wrong" for x in v) / len(v), sum(x == "dont_know" for x in v) / len(v)
        out["/".join(k)] = {"n": len(v), "correct": c, "wrong": w, "dont_know": d}
        print(f"{k[0]:<24}{k[1]:<4}{k[2]:<11}{len(v):>5}  {c[0]:.3f} [{c[1]:.3f},{c[2]:.3f}]  {w:.3f}  {d:.3f}")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "answers.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
