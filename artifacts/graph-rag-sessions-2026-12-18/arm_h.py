#!/usr/bin/env python3
"""arm_h.py: плечо H = боевой способ хаба (PPR по графу ссылок + слияние RRF ниже защищённой головы)
поверх нашего плоского поиска A, и оракул-развилка по типу вопроса. 0 токенов LLM.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-18
updated: 2026-12-18 (стенд сессий: + runs/A12, runs/H12 для ответов моделей)

Зачем. Статья 18.12 предложила развилку «факт -> поиск без графа, связка -> граф», потому что
плечо B (соседи занимают 2 слота из 5) теряло на фактах -0,033. Но в бою на хабе граф работает
иначе: `brain_graph.ppr_file_order` + `fuse_with_rerank`, первые PPR_HEAD позиций не трогаются.
Вопрос этого скрипта: теряет ли БОЕВОЙ способ на фактах и что даёт развилка сверх него.

Что считает (на 912 вопросах стенда, эталон questions.jsonl, метрика AllHops@K из score.py):
  A@K   плоский RRF(e5+BM25) топ-K заметок (тот же код, что плечо A)
  H@K   голова = первые PPR_HEAD заметок A; остальное = RRF(порядок A, порядок PPR); топ-K
  B@5   плечо B из runs/B.jsonl (соседи в слотах 4-5) для сравнения
  R@5   оракул-развилка: multihop -> B, остальные -> A (группу берём из эталона, то есть это
        ПОТОЛОК развилки при идеальном классификаторе, а не боевой результат)
K = 5 (бюджет стенда) и 12 (бюджет боевого brain_ask на хабе).
Один источник: Graph, константы PPR и rrf_fuse импортируются из боевых brain_graph/brain_lex
(папка pipe-a-studio = синк общих импортов), копии логики здесь нет.
Граф строится из index/edges.jsonl стенда (те же [[wikilink]] среза), а не из файлов волта.
Чего НЕ делает: не зовёт модели-ответчики, не трогает замороженный код стенда (CODE.sha256),
не переписывает runs/ других плеч. Выход: печать и results/arm_h.json.
"""
import json, random, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
IMPORTS = Path.home() / "Library" / "Application Support" / "pipe-a-studio"
sys.path.insert(0, str(IMPORTS))
sys.path.insert(0, str(HERE))
import brain_graph as bg  # noqa: E402  боевой модуль хаба (синк)
import brain_lex  # noqa: E402
import bench_retrieve as br  # noqa: E402
from bench_retrieve import Ours  # noqa: E402
from score import complete_rank  # noqa: E402

SEED, B = 20261218, 2000
# 18.12 стенд сессий: для ответов моделей пишем runs/A12.jsonl и runs/H12.jsonl (12 заметок, как боевой
# brain_ask). Бюджет контекста 14000 знаков на ОБА плеча одинаково: при 6000 в контекст влезло бы ~5
# заметок, и разница H12 и A12 (она живёт в местах 6-12) до модели бы не доехала.
CTX12 = 14000


def build_graph(ours):
    """Граф заметок стенда в формате bg.Graph: узел = nid, рёбра src->dst из edges.jsonl (направленные,
    как исходящие wikilinks в бою). Заметки без кусков узлами не становятся."""
    nids = sorted(ours.by_note)
    idx = {n: i for i, n in enumerate(nids)}
    out = {i: set() for i in range(len(nids))}
    for line in (HERE / "index" / "edges.jsonl").read_text().splitlines():
        e = json.loads(line)
        u, v = idx.get(e["src"]), idx.get(e["dst"])
        if u is not None and v is not None and u != v:
            out[u].add(v)
    indptr, indices = [0], []
    for u in range(len(nids)):
        indices.extend(sorted(out[u]))
        indptr.append(len(indices))
    return bg.Graph(nids, idx, np.asarray(indptr, dtype="int64"), np.asarray(indices, dtype="int64"), len(indices))


def ppr_order(g, flat, sims, ours):
    """Порядок заметок по PPR, затравка = первые PPR_SEED_TOPK заметок A с весом (лучший косинус + 1),
    как в bg.ppr_file_order; отдаёт первые PPR_TOPM узлов с ненулевой массой."""
    seed = np.zeros(len(g.stems), dtype="float64")
    for n, _ in flat[: bg.PPR_SEED_TOPK]:
        u = g.idx.get(n)
        if u is not None:
            seed[u] = max(float(sims[j]) for j in ours.by_note[n]) + 1.0
    if seed.sum() <= 0 or g.n_edges == 0:
        return []
    p = g.ppr(seed)
    top = np.argsort(-p)[: max(1, bg.PPR_TOPM)]
    return [g.stems[int(u)] for u in top if p[int(u)] > 0]


def h_order(flat_ids, ppr_ids):
    """Слияние как bg.fuse_with_rerank, но по nid: голова PPR_HEAD нетронута, хвост = RRF позиций."""
    head, rest = flat_ids[: bg.PPR_HEAD], flat_ids[bg.PPR_HEAD:]
    pos = {s: i for i, s in enumerate(rest)}
    ppr_pos = [pos[s] for s in ppr_ids if s in pos and s not in set(head)]
    if not ppr_pos:
        return flat_ids
    fused = brain_lex.rrf_fuse(list(range(len(rest))), ppr_pos)
    return head + [rest[p] for p in fused]


def allhops(notes, k, gold):
    """1.0, если какой-то допустимый набор целиком в первых k заметках."""
    return 1.0 if complete_rank(notes[:k], gold) else 0.0


def diff_ci(a, b, rnd):
    """Парная разница средних (b - a) и 95% бутстрап по вопросам."""
    n = len(a)
    d = [y - x for x, y in zip(a, b)]
    bs = sorted(sum(d[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return sum(d) / n, bs[int(.025 * B)], bs[int(.975 * B)]


def main():
    """Прогнать A/H на K=5 и 12, сравнить с B и оракул-развилкой, напечатать и записать results/arm_h.json."""
    from sentence_transformers import SentenceTransformer
    qs = [json.loads(l) for l in (HERE / "questions.jsonl").read_text().splitlines() if l.strip()]
    qs = [q for q in qs if q.get("q")]
    for i, q in enumerate(qs):
        q.setdefault("qid", i)  # та же нумерация, что в bench_retrieve и score
    runs_b = {json.loads(l)["qid"]: json.loads(l)["notes"] for l in (HERE / "runs" / "B.jsonl").read_text().splitlines()}
    m = SentenceTransformer("intfloat/multilingual-e5-base")
    qv = m.encode(["query: " + q["q"] for q in qs], normalize_embeddings=True, batch_size=64).astype("float32")
    ours = Ours()
    g = build_graph(ours)
    rows, run12 = [], {"A12": [], "H12": []}
    br.CTX_CHARS = CTX12  # ctx() читает глобал модуля; меняем только в этом процессе
    for q, v in zip(qs, qv):
        flat, sims = ours.flat_rank(v, q["q"])
        fl = [n for n, _ in flat]
        h = h_order(fl, ppr_order(g, flat, sims, ours))
        for name, order in (("A12", fl[:12]), ("H12", h[:12])):
            run12[name].append({"qid": q["qid"], "notes": order, "ctx": ours.ctx(order, sims)})
        gs = q["gold_sets"]
        b5 = runs_b[q["qid"]]
        rows.append({"qid": q["qid"], "group": q["group"],
                     "A5": allhops(fl, 5, gs), "H5": allhops(h, 5, gs), "A12": allhops(fl, 12, gs),
                     "H12": allhops(h, 12, gs), "B5": allhops(b5, 5, gs),
                     "R5": allhops(b5 if q["group"] == "multihop" else fl, 5, gs)})
    rnd = random.Random(SEED)
    out = {"graph_nodes": len(g.stems), "graph_edges": g.n_edges, "head": bg.PPR_HEAD, "groups": {}}
    print(f"граф: {len(g.stems)} узлов, {g.n_edges} рёбер; PPR_HEAD={bg.PPR_HEAD} TOPM={bg.PPR_TOPM}")
    print("group       n    A@5   H@5   B@5   R@5   A@12  H@12   H12-A12 [95%]          R5-A5 [95%]")
    for grp in ("fact", "multihop", "structural", "ALL"):
        rs = [r for r in rows if grp == "ALL" or r["group"] == grp]
        mean = {k: sum(r[k] for r in rs) / len(rs) for k in ("A5", "H5", "B5", "R5", "A12", "H12")}
        d12 = diff_ci([r["A12"] for r in rs], [r["H12"] for r in rs], rnd)
        dr = diff_ci([r["A5"] for r in rs], [r["R5"] for r in rs], rnd)
        out["groups"][grp] = {"n": len(rs), **mean, "H12-A12": d12, "R5-A5": dr}
        print(f"{grp:10s} {len(rs):4d}  " + "  ".join(f"{mean[k]:.3f}" for k in ("A5", "H5", "B5", "R5", "A12", "H12"))
              + f"   {d12[0]:+.3f} [{d12[1]:+.3f},{d12[2]:+.3f}]   {dr[0]:+.3f} [{dr[1]:+.3f},{dr[2]:+.3f}]")
    for name, rs in run12.items():
        (HERE / "runs" / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "arm_h.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
