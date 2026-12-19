#!/usr/bin/env python3
"""bench_index.py: построить общие индексы среза для всех плеч бенчмарка (наш стек и Neo4j).

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · Operator: Anton · 2026-12-08
updated: 2026-12-08

Зачем: все плечи обязаны видеть ОДНИ и те же куски и ОДНИ и те же векторы, иначе сравниваем
не поиск, а нарезку. Поэтому кусочки и эмбеддинги считаются один раз здесь, а Neo4j получает
ровно эти байты.

Вход: slice/notes (из build_slice.py). Выход: index/chunks.jsonl, index/emb.npy (float32, L2-норм),
index/edges.jsonl (рёбра [[wikilink]] внутри среза), и база Neo4j (Note, Chunk, HAS_CHUNK, LINKS_TO,
векторный индекс chunk_emb, полнотекстовый chunk_ft).
Чего НЕ делает: не задаёт вопросов, не считает метрики, не трогает волт.
Модель эмбеддингов: intfloat/multilingual-e5-base из кэша brain-search-runtime (офлайн), seed не нужен:
инференс детерминирован на CPU/MPS с точностью до float.
"""
import json, os, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("HF_HUB_CACHE", "/Volumes/Vault/Work/AI-Workspace/projects/brain-search-runtime/models/hub")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
NOTES = HERE / "slice" / "notes"
IDX = HERE / "index"
CHUNK = 1000      # символов на кусок: близко к бюджету brain.py, одинаково для всех плеч
OVERLAP = 150
NEO = ("bolt://127.0.0.1:7687", ("neo4j", os.environ.get("NEO4J_PASS", "benchpass-local-only")))
WIKI = re.compile(r"\[\[([^\]|#]+)")


def note_id(p: Path) -> str:
    """Идентификатор заметки = путь относительно среза (стабилен, совпадает с манифестом)."""
    return str(p.relative_to(NOTES))


def chunks_of(text: str):
    """Нарезать текст окнами CHUNK с перекрытием OVERLAP. Пустой текст даёт пустой список."""
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + CHUNK])
        if i + CHUNK >= len(text):
            break
        i += CHUNK - OVERLAP
    return out


def build_files():
    """Собрать chunks.jsonl и edges.jsonl. Возвращает (chunks, edges)."""
    notes = sorted(NOTES.rglob("*.md"))
    by_stem = {p.stem.lower(): note_id(p) for p in notes}
    chunks, edges = [], set()
    for p in notes:
        nid, text = note_id(p), p.read_text(encoding="utf-8", errors="replace")
        title = p.stem
        for k, c in enumerate(chunks_of(text)):
            # заголовок заметки в начале куска: и вектору, и BM25 честно одинаково
            chunks.append({"cid": f"{nid}#{k}", "nid": nid, "title": title, "text": f"{title}\n{c}"})
        for link in set(WIKI.findall(text)):
            tgt = by_stem.get(Path(link.strip()).name.lower())
            if tgt and tgt != nid:
                edges.add((nid, tgt))
    IDX.mkdir(exist_ok=True)
    (IDX / "chunks.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks))
    (IDX / "edges.jsonl").write_text("".join(json.dumps({"src": a, "dst": b}, ensure_ascii=False) + "\n"
                                             for a, b in sorted(edges)))
    return chunks, sorted(edges)


def embed(chunks):
    """Эмбеддинги e5 с префиксом 'passage: ', L2-нормированные, сохраняются в emb.npy."""
    import numpy as np
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer("intfloat/multilingual-e5-base")
    v = m.encode(["passage: " + c["text"] for c in chunks], batch_size=64, normalize_embeddings=True,
                 show_progress_bar=False).astype("float32")
    np.save(IDX / "emb.npy", v)
    return v


def load_neo4j(chunks, edges, emb):
    """Залить те же куски, векторы и рёбра в Neo4j и создать векторный и полнотекстовый индексы."""
    from neo4j import GraphDatabase
    drv = GraphDatabase.driver(NEO[0], auth=NEO[1])
    with drv.session() as s:
        s.run("MATCH (n) DETACH DELETE n")  # локальная тестовая база стенда, только наши данные
        for q in ["DROP INDEX chunk_emb IF EXISTS", "DROP INDEX chunk_ft IF EXISTS"]:
            s.run(q)
        s.run("CREATE CONSTRAINT note_id IF NOT EXISTS FOR (n:Note) REQUIRE n.id IS UNIQUE")
        notes = sorted({c["nid"]: c["title"] for c in chunks}.items())
        s.run("UNWIND $rows AS r MERGE (n:Note {id:r[0]}) SET n.title=r[1]", rows=notes)
        B = 500
        for i in range(0, len(chunks), B):
            rows = [{"cid": c["cid"], "nid": c["nid"], "text": c["text"], "emb": emb[i + j].tolist()}
                    for j, c in enumerate(chunks[i:i + B])]
            s.run("UNWIND $rows AS r MATCH (n:Note {id:r.nid}) "
                  "CREATE (c:Chunk {id:r.cid, text:r.text, embedding:r.emb}) CREATE (n)-[:HAS_CHUNK]->(c)",
                  rows=rows)
        s.run("UNWIND $rows AS r MATCH (a:Note {id:r[0]}),(b:Note {id:r[1]}) MERGE (a)-[:LINKS_TO]->(b)",
              rows=[list(e) for e in edges])
        s.run("CREATE VECTOR INDEX chunk_emb IF NOT EXISTS FOR (c:Chunk) ON c.embedding "
              "OPTIONS {indexConfig:{`vector.dimensions`:%d, `vector.similarity_function`:'cosine'}}" % emb.shape[1])
        s.run("CREATE FULLTEXT INDEX chunk_ft IF NOT EXISTS FOR (c:Chunk) ON EACH [c.text]")
        s.run("CALL db.awaitIndexes(600)")
        cnt = s.run("MATCH (n:Note) WITH count(n) AS n MATCH (c:Chunk) WITH n, count(c) AS c "
                    "MATCH ()-[r:LINKS_TO]->() RETURN n, c, count(r) AS e").single()
    drv.close()
    return dict(cnt)


if __name__ == "__main__":
    ch, ed = build_files()
    em = embed(ch)
    print(json.dumps({"chunks": len(ch), "edges": len(ed), "dim": int(em.shape[1]),
                      "neo4j": load_neo4j(ch, ed, em)}, ensure_ascii=False))
