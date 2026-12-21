#!/usr/bin/env python3
"""Russian-only view: R01-R05 (Russian exact title) + B01-B10 (Russian paraphrase).

Columns: author's lexical as is / bench copy with Russian stopwords / pure semantic bge-m3 / hybrid.
Writes results_ru.json and results_ru.md. Rank = position of the gold path in the top 6, '-' = absent.
"""
import json
import pathlib
import re

B = pathlib.Path(__file__).resolve().parent
Q = [json.loads(l) for l in open(B / "questions_ru.jsonl")]
Q += [q for q in (json.loads(l) for l in open(B / "questions.jsonl")) if q["cat"] == "paraphrase"]
COLS = [c for c in ["osb_lexical", "osb_lexical_ru", "osb_semantic", "osb_hybrid"]
        if all((B / "raw" / c / f"{q['id']}.stdout.txt").exists() for q in Q)]


def top(engine, qid):
    so = (B / "raw" / engine / f"{qid}.stdout.txt").read_text(errors="ignore")
    if engine == "osb_semantic":
        return [m.group(1).strip() for m in (re.match(r"\s*\d+\.\s+[-\d.]+\s+(.+)$", l) for l in so.splitlines()) if m]
    try:
        return [r["path"] for r in json.loads(so)]
    except Exception:
        return []


out = {"columns": COLS, "rows": [], "summary": {}}
for q in Q:
    row = {"id": q["id"], "cat": q["cat"], "q": q["q"], "gold": q["gold"]}
    for c in COLS:
        lst = top(c, q["id"])
        row[c] = lst.index(q["gold"]) + 1 if q["gold"] in lst else None
        row[c + "_top3"] = lst[:3]
    out["rows"].append(row)
for c in COLS:
    out["summary"][c] = {}
    for cat in ("ru_exact", "paraphrase", "all"):
        sub = [r for r in out["rows"] if cat == "all" or r["cat"] == cat]
        out["summary"][c][cat] = {"n": len(sub), "top1": sum(1 for r in sub if r[c] == 1),
                                  "top6": sum(1 for r in sub if r[c] and r[c] <= 6)}
(B / "results_ru.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
L = ["| Column | RU exact title top-1/top-6 (of 5) | RU paraphrase top-1/top-6 (of 10) | all RU top-1/top-6 (of 15) |", "|---|---|---|---|"]
for c in COLS:
    s = out["summary"][c]
    L.append(f"| {c} | {s['ru_exact']['top1']}/{s['ru_exact']['top6']} | {s['paraphrase']['top1']}/{s['paraphrase']['top6']} | {s['all']['top1']}/{s['all']['top6']} |")
L += ["", "| id | " + " | ".join(COLS) + " | query |", "|---|" + "---|" * (len(COLS) + 1)]
for r in out["rows"]:
    L.append(f"| {r['id']} | " + " | ".join(str(r[c] or "-") for c in COLS) + f" | {r['q']} |")
(B / "results_ru.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
