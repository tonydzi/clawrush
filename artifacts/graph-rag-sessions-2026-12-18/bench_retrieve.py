#!/usr/bin/env python3
"""bench_retrieve.py: прогнать 4 плеча поиска по questions.jsonl и записать найденное (0 токенов LLM).

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-08

Плечи (бюджет у всех одинаковый: 5 заметок, контекст до CTX_CHARS символов):
  A  ours_flat     наш принцип без графа: вектор e5 + BM25, слияние RRF, куски -> заметки
  B  ours_graph    A + граф поверх: топ-3 заметки A и 2 лучших соседа по [[wikilink]] (обе стороны),
                   соседи ранжируются близостью своего лучшего куска к вопросу. Так ходит наша
                   sqlite-graph-memory / relate-vault-memory: граф дополняет поиск, а не заменяет.
  C  neo4j_hybrid  Neo4j HybridRetriever (векторный индекс + полнотекстовый Lucene) из neo4j-graphrag
  D  neo4j_graph   Neo4j HybridCypherRetriever: тот же гибрид + Cypher-обход LINKS_TO, соседи
                   сортируются Cypher-ом по vector.similarity.cosine к вопросу (рецепт VectorCypher)
  E, F             C и D с настройкой: ranker=linear alpha=0.5 и effective_search_ratio=4 (больше
                   кандидатов приближённому HNSW). C/D = «из коробки», E/F = «как настроил бы инженер».
                   Замер 08.12: HNSW Neo4j совпал с точным перебором numpy на 0,707 топ-10 кусков.
Вход: questions.jsonl, index/*, живой Neo4j. Выход: runs/<arm>.jsonl по строке на вопрос:
  {qid, notes:[nid x<=5], ctx:"...", ms}
Чего НЕ делает: не считает метрики (score.py) и не вызывает модели-ответчики (answer.py).
"""
import json, os, re, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
os.environ.setdefault("HF_HUB_CACHE", "/Volumes/Vault/Work/AI-Workspace/projects/brain-search-runtime/models/hub")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
IDX, RUNS = HERE / "index", HERE / "runs"
K_NOTES, CTX_CHARS, POOL = 5, 6000, 50
NEO = ("bolt://127.0.0.1:7687", ("neo4j", os.environ.get("NEO4J_PASS", "benchpass-local-only")))
TOK = re.compile(r"\w+", re.U)


def tok(s):
    """Токены для BM25: слова в нижнем регистре (рус/англ одинаково)."""
    return TOK.findall(s.lower())


class Ours:
    """Наш стек в памяти: матрица e5 и BM25 по тем же кускам, что лежат в Neo4j."""

    def __init__(self):
        from rank_bm25 import BM25Okapi
        self.chunks = [json.loads(l) for l in (IDX / "chunks.jsonl").read_text().splitlines()]
        self.emb = np.load(IDX / "emb.npy")
        self.bm25 = BM25Okapi([tok(c["text"]) for c in self.chunks])
        self.nbr = {}
        for l in (IDX / "edges.jsonl").read_text().splitlines():
            e = json.loads(l)
            self.nbr.setdefault(e["src"], set()).add(e["dst"])
            self.nbr.setdefault(e["dst"], set()).add(e["src"])
        self.by_note = {}
        for i, c in enumerate(self.chunks):
            self.by_note.setdefault(c["nid"], []).append(i)

    def flat_rank(self, qv, q):
        """RRF(k=60) вектора и BM25 по кускам, затем заметка = её лучший кусок. Возвращает [(nid, score)]."""
        sims = self.emb @ qv
        v_top = np.argsort(-sims)[:POOL]
        b = self.bm25.get_scores(tok(q))
        b_top = np.argsort(-b)[:POOL]
        rrf = {}
        for r, i in enumerate(v_top):
            rrf[int(i)] = rrf.get(int(i), 0) + 1 / (60 + r + 1)
        for r, i in enumerate(b_top):
            if b[i] > 0:  # BM25 с нулём совпадений не голосует
                rrf[int(i)] = rrf.get(int(i), 0) + 1 / (60 + r + 1)
        notes = {}
        for i, s in rrf.items():
            n = self.chunks[i]["nid"]
            notes[n] = max(notes.get(n, 0), s)
        return sorted(notes.items(), key=lambda x: -x[1]), sims

    def ctx(self, nids, sims):
        """Контекст: лучший по вектору кусок каждой заметки по порядку, до CTX_CHARS."""
        parts, left = [], CTX_CHARS
        for n in nids:
            i = max(self.by_note[n], key=lambda j: sims[j])
            head = f"[{n}]\n"
            if left < len(head) + 2 + 50:  # меньше 50 знаков текста не добавляем: бюджет строгий
                break
            t = self.chunks[i]["text"][:max(left - len(head) - 2, 0)]  # бюджет считает и заголовок, и разделитель
            parts.append(head + t)
            left -= len(head) + len(t) + 2
            if left <= 0:
                break
        return "\n\n".join(parts)

    def arm_a(self, qv, q):
        """A: топ-5 заметок плоского RRF (вектор+BM25), без графа. Вернуть (nids, ctx)."""
        r, sims = self.flat_rank(qv, q)
        nids = [n for n, _ in r[:K_NOTES]]
        return nids, self.ctx(nids, sims)

    def arm_b(self, qv, q):
        """B: топ-3 плоского + 2 лучших соседа из общего котла соседей всех трёх. Вернуть (nids, ctx)."""
        r, sims = self.flat_rank(qv, q)
        top = [n for n, _ in r[:3]]
        # сосед без кусков (не должен быть: рёбра только внутри среза) отсекается, а не роняет KeyError
        cand = {m for n in top for m in self.nbr.get(n, ()) if m not in top and m in self.by_note}
        best = sorted(cand, key=lambda m: -max(sims[j] for j in self.by_note[m]))
        nids = top + best[: K_NOTES - len(top)]
        for n, _ in r:  # нет соседей -> добиваем из плоского списка, бюджет тот же
            if len(nids) >= K_NOTES:
                break
            if n not in nids:
                nids.append(n)
        return nids, self.ctx(nids, sims)

    def arm_g(self, qv, q):
        """G = наш граф v2 (08.12 23:05, придуман ПОСЛЕ структурных цифр, поэтому отдельное плечо, B не трогаем):
        соседи берутся по опорным заметкам ПО ПОРЯДКУ (сначала соседи первой), внутри опорной по близости
        к вопросу. Так делает рецепт Neo4j VectorCypher (плечо D), обогнавший B на структурных вопросах.
        Честная проверка G: только группы fact и multihop, их результатов на момент правки никто не видел."""
        r, sims = self.flat_rank(qv, q)
        top = [n for n, _ in r[:3]]
        nids = list(top)
        for n in top:
            for m in sorted((m for m in self.nbr.get(n, ()) if m in self.by_note), key=lambda m: -max(sims[j] for j in self.by_note[m])):
                if len(nids) >= K_NOTES:
                    break
                if m not in nids:
                    nids.append(m)
        for n, _ in r:
            if len(nids) >= K_NOTES:
                break
            if n not in nids:
                nids.append(n)
        return nids, self.ctx(nids, sims)


class Neo:
    """Плечи на neo4j-graphrag поверх тех же кусков и векторов в Neo4j."""

    GRAPH_Q = ("MATCH (n:Note)-[:HAS_CHUNK]->(node) "
               "OPTIONAL MATCH (n)-[:LINKS_TO]-(m:Note)-[:HAS_CHUNK]->(mc:Chunk) "
               "WITH node, score, n, m, max(vector.similarity.cosine(mc.embedding, $qv)) AS ms "
               "ORDER BY ms DESC "
               "RETURN node.id AS cid, node.text AS text, n.id AS nid, score, "
               "[x IN collect(m.id) WHERE x IS NOT NULL][..4] AS nbrs "
               # без этой строки порядок после группировки collect() не определён (баг 08.12, F упал на 0,19)
               "ORDER BY score DESC")

    def __init__(self, tuned=False):
        # tuned=True: linear-ранкер и в 4 раза больше кандидатов ANN (плечи E/F)
        self.kw = {"ranker": "linear", "alpha": 0.5, "effective_search_ratio": 4} if tuned else {}
        from neo4j import GraphDatabase
        from neo4j_graphrag.retrievers import HybridRetriever, HybridCypherRetriever
        self.drv = GraphDatabase.driver(NEO[0], auth=NEO[1])
        self.h = HybridRetriever(self.drv, "chunk_emb", "chunk_ft", embedder=None,
                                 return_properties=["id", "text"])
        self.hc = HybridCypherRetriever(self.drv, "chunk_emb", "chunk_ft", self.GRAPH_Q, embedder=None)

    @staticmethod
    def lucene(q):
        """Экранировать спецсимволы Lucene, иначе полнотекстовый индекс падает на «?» и скобках."""
        return re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', r"\\\1", q)

    def arm_c(self, qv, q):
        """C/E: HybridRetriever Neo4j, куски -> первые 5 разных заметок. Вернуть (nids, ctx)."""
        res = self.h.get_search_results(query_text=self.lucene(q), query_vector=qv.tolist(), top_k=POOL, **self.kw)
        # сначала ровно 5 заметок (бюджет текста не урезает список: иначе recall C/E занижен, панель 08.12),
        # затем контекст из их лучших по гибриду кусков в том же порядке
        nids, texts = [], {}
        for rec in res.records:
            node = rec["node"]
            n = node["id"].rsplit("#", 1)[0]
            if n not in nids:
                nids.append(n)
                texts[n] = node["text"]
            if len(nids) >= K_NOTES:
                break
        parts, left = [], CTX_CHARS
        for n in nids:
            head = f"[{n}]\n"
            if left < len(head) + 2 + 50:  # меньше 50 знаков текста не добавляем: бюджет строгий
                break
            t = texts[n][:max(left - len(head) - 2, 0)]
            parts.append(head + t)
            left -= len(head) + len(t) + 2
        return nids, "\n\n".join(parts)

    def arm_d(self, qv, q):
        """D/F: HybridCypherRetriever, 3 опорные заметки + их соседи по LINKS_TO по порядку. (nids, ctx)."""
        res = self.hc.get_search_results(query_text=self.lucene(q), query_vector=qv.tolist(), top_k=POOL,
                                         query_params={"qv": qv.tolist()}, **self.kw)
        nids, texts = [], {}
        recs = list(res.records)
        anchors = []  # как в B: 3 РАЗНЫЕ опорные заметки (строки = куски, их бывает несколько на заметку)
        for rec in recs:
            if rec["nid"] not in nids:
                nids.append(rec["nid"])
                texts[rec["nid"]] = rec["text"]
                anchors.append(rec)
            if len(anchors) == 3:
                break
        for rec in anchors:
            for m in rec["nbrs"]:
                if len(nids) >= K_NOTES:
                    break
                if m not in nids:
                    nids.append(m)
        for rec in recs:
            if len(nids) >= K_NOTES:
                break
            if rec["nid"] not in nids:
                nids.append(rec["nid"])
                texts[rec["nid"]] = rec["text"]
        nids = nids[:K_NOTES]
        missing = [n for n in nids if n not in texts]
        if missing:  # текст соседа: его лучший кусок к вопросу, тоже Cypher-ом
            with self.drv.session() as s:
                for r in s.run("UNWIND $ids AS i MATCH (n:Note {id:i})-[:HAS_CHUNK]->(c) "
                               "WITH i, c ORDER BY vector.similarity.cosine(c.embedding,$qv) DESC "
                               "RETURN i, collect(c.text)[0] AS t", ids=missing, qv=qv.tolist()):
                    texts[r["i"]] = r["t"]
        parts, left = [], CTX_CHARS
        for n in nids:
            head = f"[{n}]\n"
            if left < len(head) + 2 + 50:  # меньше 50 знаков текста не добавляем: бюджет строгий
                break
            t = (texts.get(n) or "")[:max(left - len(head) - 2, 0)]
            parts.append(head + t)
            left -= len(head) + len(t) + 2
            if left <= 0:
                break
        return nids, "\n\n".join(parts)


def main(arms=("A", "B", "C", "D", "E", "F", "G"), limit=None):
    """Прогнать плечи arms по вопросам (limit = первые N для дымового теста) и записать runs/<arm>.jsonl."""
    # векторы вопросов считаются один раз и одинаковы для всех плеч; время ms = только поиск плеча
    from sentence_transformers import SentenceTransformer
    qs = [json.loads(l) for l in (HERE / "questions.jsonl").read_text().splitlines() if l.strip()]
    qs = [q for q in qs if q.get("q")]
    for i, q in enumerate(qs):
        q.setdefault("qid", i)
    qs = qs[:limit] if limit else qs
    m = SentenceTransformer("intfloat/multilingual-e5-base")
    qv = m.encode(["query: " + q["q"] for q in qs], normalize_embeddings=True, batch_size=64).astype("float32")
    ours, neo, neot = Ours(), Neo(), Neo(tuned=True)
    fn = {"A": ours.arm_a, "B": ours.arm_b, "C": neo.arm_c, "D": neo.arm_d, "E": neot.arm_c, "F": neot.arm_d, "G": ours.arm_g}
    RUNS.mkdir(exist_ok=True)
    for a in arms:
        with (RUNS / f"{a}.jsonl").open("w", encoding="utf-8") as f:
            for q, v in zip(qs, qv):
                t = time.perf_counter()
                nids, ctx = fn[a](v, q["q"])
                f.write(json.dumps({"qid": q["qid"], "notes": nids, "ctx": ctx,
                                    "ms": round((time.perf_counter() - t) * 1000, 1)}, ensure_ascii=False) + "\n")
        print(a, "done", len(qs))


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    main(limit=lim)
