#!/usr/bin/env python3
"""Score raw outputs against questions.jsonl. Writes results.json and results.md.

Rank rules (fixed before scoring):
- osb_lexical / osb_hybrid: stdout is a JSON list, rank = position of the gold path.
- osb_semantic: stdout lines "N. score path", rank = position of the gold path.
- brain_ask: its ranked note list is the numbered "Ступень 3" block ("N. [rr=..." then "src:").
  rank = position of the gold path among those src lines (vault-relative, slashes normalised).
  "mentioned" = the gold file name appears anywhere in the whole answer (any tier, any text).
"""
import json
import pathlib
import re
import statistics
import sys

B = pathlib.Path(__file__).resolve().parent
Q = [json.loads(l) for l in open(B / "questions.jsonl")]
INDEXED = set(json.loads((B / "brain_ask_indexed_gold.json").read_text())) if (B / "brain_ask_indexed_gold.json").exists() else None
RAWDIR = {"brain_ask_same_pile": "brain_ask_top60"}
CORPUS = {l.strip()[2:] for l in open(B / "corpus_files.txt")}
ENGINES = [e for e in ["osb_lexical", "osb_lexical_ru", "osb_semantic", "osb_hybrid", "brain_ask", "brain_ask_same_pile"]
           if (B / "raw" / RAWDIR.get(e, e) / "_timing.json").exists()]


def norm(p):
    p = p.strip().replace("\\", "/")
    p = re.sub(r"^.*?/Anton-Knowledge/", "", p)
    return p


def ranked(engine, qid):
    so = (B / "raw" / RAWDIR.get(engine, engine) / f"{qid}.stdout.txt").read_text(errors="ignore")
    if engine in ("osb_lexical", "osb_lexical_ru", "osb_hybrid"):
        try:
            return [r["path"] for r in json.loads(so)], so
        except Exception:
            return [], so
    if engine == "osb_semantic":
        out = []
        for line in so.splitlines():
            m = re.match(r"\s*\d+\.\s+[-\d.]+\s+(.+)$", line)
            if m:
                out.append(m.group(1).strip())
        return out, so
    # brain_ask: numbered deep block only
    out, in_item = [], False
    for line in so.splitlines():
        if re.match(r"\s*\d+\.\s+\[rr=", line):
            in_item = True
            continue
        m = re.match(r"\s+src:\s+(.+)$", line)
        if m and in_item:
            p = norm(m.group(1))
            if p not in out:
                out.append(p)
            in_item = False
    if engine == "brain_ask_same_pile":  # keep only paths that exist in the 2,592-note copy, re-number
        out = [p for p in out if p in CORPUS]
    return out, so


res = {"questions": len(Q), "engines": {}, "per_question": []}
perq = {q["id"]: {"id": q["id"], "cat": q["cat"]} for q in Q}
for e in ENGINES:
    timing = json.loads((B / "raw" / RAWDIR.get(e, e) / "_timing.json").read_text())
    sec = {r["id"]: r["sec"] for r in timing["rows"]}
    rcs = {r["id"]: r["rc"] for r in timing["rows"]}
    rows = []
    for q in Q:
        lst, so = ranked(e, q["id"])
        rank = lst.index(q["gold"]) + 1 if q["gold"] in lst else None
        mentioned = pathlib.Path(q["gold"]).name in so or pathlib.Path(q["gold"]).stem in so
        rows.append({"id": q["id"], "cat": q["cat"], "rank": rank, "n": len(lst), "mentioned": mentioned,
                     "sec": sec[q["id"]], "rc": rcs[q["id"]]})
        perq[q["id"]][e] = rank
        if e == "brain_ask":
            perq[q["id"]]["brain_ask_mentioned"] = mentioned

    def agg(sub):
        n = len(sub)
        return {"n": n,
                "top1": sum(1 for r in sub if r["rank"] == 1),
                "top6": sum(1 for r in sub if r["rank"] and r["rank"] <= 6),
                "mentioned": sum(1 for r in sub if r["mentioned"])}
    summary = {"all": agg(rows)}
    for c in ("exact", "paraphrase", "mixed"):
        summary[c] = agg([r for r in rows if r["cat"] == c])
    if e.startswith("brain_ask") and INDEXED is not None:
        gold = {q["id"]: q["gold"] for q in Q}
        summary["gold_in_index_only"] = agg([r for r in rows if gold[r["id"]] in INDEXED])
    secs = sorted(r["sec"] for r in rows)
    summary["sec_median"] = round(statistics.median(secs), 2)
    summary["sec_min"] = secs[0]
    summary["sec_max"] = secs[-1]
    summary["nonzero_rc"] = sum(1 for r in rows if r["rc"] != 0)
    summary["load_start"] = timing.get("load_start")
    summary["load_end"] = timing.get("load_end")
    res["engines"][e] = {"summary": summary, "rows": rows}
res["per_question"] = list(perq.values())
(B / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))

L = ["| Engine | Top-1 | Top-6 | exact top-1/top-6 | paraphrase top-1/top-6 | mixed top-1/top-6 | median s (min-max) |",
     "|---|---|---|---|---|---|---|"]
for e in ENGINES:
    s = res["engines"][e]["summary"]
    f = lambda k: f"{s[k]['top1']}/{s[k]['top6']} of {s[k]['n']}"
    L.append(f"| {e} | {s['all']['top1']}/30 | {s['all']['top6']}/30 | {f('exact')} | {f('paraphrase')} | {f('mixed')} | "
             f"{s['sec_median']} ({s['sec_min']}-{s['sec_max']}) |")
if "brain_ask" in res["engines"]:
    s = res["engines"]["brain_ask"]["summary"]
    L.append("")
    L.append(f"brain_ask, gold file named anywhere in the answer: {s['all']['mentioned']}/30")
    if "gold_in_index_only" in s:
        g = s["gold_in_index_only"]
        L.append(f"brain_ask on the {g['n']} questions whose gold file is in its vector index: "
                 f"top-1 {g['top1']}, top-6 {g['top6']}, named anywhere {g['mentioned']}")
L.append("")
L.append("| id | cat | " + " | ".join(ENGINES) + " |")
L.append("|---|---|" + "---|" * len(ENGINES))
for p in res["per_question"]:
    L.append(f"| {p['id']} | {p['cat']} | " + " | ".join(str(p.get(e) or "-") for e in ENGINES) + " |")
(B / "results.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
