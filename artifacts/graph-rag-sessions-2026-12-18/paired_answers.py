"""Paired answer comparison between two arms: same (model, question) in both arms, bootstrap clustered by question.

Why: pooled rows in score_answers.py mix uneven model coverage (GLM is partial). This compares only
pairs that exist in both arms. Input: answers/<CURRENT>/judged.jsonl. Output: table to stdout.
Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · S13066 · updated: 2026-12-18"""
import json, random, sys
from pathlib import Path

HERE = Path(__file__).parent
cur = (HERE / "answers" / "CURRENT").read_text().strip()
rows = [json.loads(l) for l in open(HERE / "answers" / cur / "judged.jsonl")]
v = {}
for r in rows:  # last verdict wins, same rule as score_answers
    v[(r["rail"], r["arm"], r["qid"])] = (r["verdict"] == "correct", r["group"])
EXCL = set(sys.argv[3:]) if len(sys.argv) > 3 else {"glm"}


def paired(a, b, group):
    """Per-question mean of (b correct - a correct) over models present in both arms; bootstrap by question."""
    per_q = {}
    for (rail, arm, qid), (ok, g) in v.items():
        if arm != a or rail in EXCL or (group != "ALL" and g != group):
            continue
        other = v.get((rail, b, qid))
        if other is None:
            continue
        per_q.setdefault(qid, []).append(int(other[0]) - int(ok))
    qs = list(per_q)
    if not qs:
        return None
    mean = lambda ks: sum(sum(per_q[k]) for k in ks) / sum(len(per_q[k]) for k in ks)
    rnd = random.Random(7)
    boots = sorted(mean([rnd.choice(qs) for _ in qs]) for _ in range(2000))
    return len(qs), sum(len(x) for x in per_q.values()), mean(qs), boots[50], boots[1949]


a, b = sys.argv[1], sys.argv[2]
for g in ("fact", "multihop", "structural", "ALL"):
    r = paired(a, b, g)
    if r:
        print(f"{b}-{a} {g:10s} questions={r[0]:3d} pairs={r[1]:4d} diff={r[2]:+.3f} [{r[3]:+.3f},{r[4]:+.3f}]")
