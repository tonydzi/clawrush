#!/usr/bin/env python3
"""score.py: метрики поиска по runs/<arm>.jsonl против эталона questions.jsonl (0 токенов).

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-08

Эталон вопроса = gold_sets: СПИСОК допустимых наборов заметок (any-of). Метрики на бюджете 5 заметок:
  AllHops@5  1, если хотя бы один допустимый набор найден ЦЕЛИКОМ; одна заметка из пары не считается
  MRR        1/ранг, на котором набор стал полным (ранг последней найденной заметки набора), иначе 0
  NoteRecall доля заметок лучшего набора, попавших в выдачу (частичный успех виден отдельно)
Интервалы: 95% бутстрап по вопросам (2000 повторов, seed фиксирован); парная разница плеч тоже бутстрап.
Выход: печать таблицы и results/summary.json. Чего НЕ делает: не оценивает ответы моделей.
"""
import json, random, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED, B = 20261208, 2000


def complete_rank(notes, gold_sets):
    """Ранг (1-based), на котором какой-то набор из gold_sets стал полным; None, если ни один не полон."""
    best = None
    for gs in gold_sets:
        if not gs or not all(g in notes for g in gs):
            continue
        r = max(notes.index(g) for g in gs) + 1
        best = r if best is None else min(best, r)
    return best


def note_recall(notes, gold_sets):
    """Лучшая доля найденных заметок по всем допустимым наборам (0..1)."""
    return max((sum(g in notes for g in gs) / len(gs) for gs in gold_sets if gs), default=0.0)


def per_q(run_rows, qs):
    """Построчные метрики: {qid: (allhops, mrr, recall)}."""
    out = {}
    for r in run_rows:
        q = qs.get(r["qid"])
        if not q:
            continue
        rank = complete_rank(r["notes"][:5], q["gold_sets"])
        out[r["qid"]] = (1.0 if rank else 0.0, 1.0 / rank if rank else 0.0, note_recall(r["notes"][:5], q["gold_sets"]))
    return out


def ci(vals, rnd):
    """95% бутстрап-интервал среднего; пустой список даёт (0,0,0)."""
    if not vals:
        return (0.0, 0.0, 0.0)
    n, m = len(vals), sum(vals) / len(vals)
    bs = sorted(sum(vals[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return (m, bs[int(0.025 * B)], bs[int(0.975 * B)])


def main(arms=("A", "B", "C", "D", "E", "F", "G")):
    """Посчитать метрики всех плеч по группам и парные разницы, записать results/summary.json."""
    qs = {}
    for i, q in enumerate(x for x in map(json.loads, filter(str.strip, (HERE / "questions.jsonl").read_text().splitlines()))
                          if x.get("q")):
        q.setdefault("qid", i)
        qs[q["qid"]] = q
    res = {}
    for a in arms:
        p = HERE / "runs" / f"{a}.jsonl"
        if p.exists():
            res[a] = per_q([json.loads(l) for l in p.read_text().splitlines()], qs)
    groups = sorted({q["group"] for q in qs.values()}) + ["ALL"]
    summary = {}
    rnd = random.Random(SEED)
    print(f"{'group':<11}{'arm':<4}{'n':>5}  AllHops@5 [95%]        MRR    NoteRecall")
    for g in groups:
        for a, pq in res.items():
            ids = [k for k in pq if g == "ALL" or qs[k]["group"] == g]
            ah = ci([pq[k][0] for k in ids], rnd)
            mrr = sum(pq[k][1] for k in ids) / max(len(ids), 1)
            rec = sum(pq[k][2] for k in ids) / max(len(ids), 1)
            summary[f"{g}/{a}"] = {"n": len(ids), "allhops": ah, "mrr": mrr, "recall": rec}
            print(f"{g:<11}{a:<4}{len(ids):>5}  {ah[0]:.3f} [{ah[1]:.3f},{ah[2]:.3f}]  {mrr:.3f}  {rec:.3f}")
    # парные разницы ключевых пар: наш граф против их графа, и движок против движка без графа
    pairs = [("G", "D"), ("G", "B"), ("B", "D"), ("B", "F"), ("A", "C"), ("A", "E"), ("B", "A"), ("D", "C"), ("F", "E")]
    print("\nпарная разница AllHops@5 (первое минус второе), 95% бутстрап:")
    for g in groups:
        for x, y in pairs:
            if x in res and y in res:
                ids = [k for k in res[x] if k in res[y] and (g == "ALL" or qs[k]["group"] == g)]
                d = ci([res[x][k][0] - res[y][k][0] for k in ids], rnd)
                summary[f"{g}/{x}-{y}"] = d
                print(f"  {g:<11}{x}-{y}: {d[0]:+.3f} [{d[1]:+.3f},{d[2]:+.3f}] n={len(ids)}")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
