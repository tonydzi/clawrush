#!/usr/bin/env python3
"""Runner: one engine over questions.jsonl, raw stdout/stderr + wall time per question.

Usage: python3 run.py <osb_lexical|osb_hybrid|osb_semantic|brain_ask>
"""
import json
import os
import pathlib
import subprocess
import sys
import time

S = pathlib.Path(__file__).resolve().parent.parent
engine = sys.argv[1]
QFILE = sys.argv[2] if len(sys.argv) > 2 else "questions.jsonl"
UV = [os.path.expanduser("~/.local/bin/uv"), "run", "--no-project", "--python", "3.12", "python"]
OSB = S / "osb"
env = dict(
    os.environ,
    OBSIDIAN_VAULT_PATH=str(S / "corpus"),
    OBSIDIAN_ENV_FILE=str(S / "bench/none.env"),
    OLLAMA_URL="http://localhost:11435",
    XDG_STATE_HOME=str(S / "bench/state"),  # the toolkit's search log stays in the scratchpad
)


def cmd(q):
    if engine == "osb_lexical":
        return UV + [str(OSB / "scripts/vault_search.py"), q, "--limit", "6", "--lexical"], str(OSB)
    if engine == "osb_lexical_ru":  # bench copy with Russian stopwords added, otherwise identical
        return UV + [str(S / "osb_ru/scripts/vault_search.py"), q, "--limit", "6", "--lexical"], str(S / "osb_ru")
    if engine == "osb_hybrid":  # the author's default once an index exists: lexical + semantic fused
        return UV + [str(OSB / "scripts/vault_search.py"), q, "--limit", "6"], str(OSB)
    if engine == "osb_semantic":  # pure meaning search
        return UV + [str(OSB / "scripts/eval/semantic_search.py"), "--path", str(S / "corpus"),
                     "--query", q, "--limit", "6"], str(OSB)
    if engine == "brain_ask":
        return ["python3", os.path.expanduser("~/Obsidian/_imports/brain_ask.py"), q], os.path.expanduser("~")
    if engine == "brain_ask_top60":  # same engine, prints all 60 reranked files instead of 12
        env["BRAIN_ASK_REEXEC"] = "1"  # stop brain_ask re-executing itself past the wrapper
        return [os.path.expanduser("~/.brain-venv/bin/python"), str(S / "bench/ba_top60.py"), q], os.path.expanduser("~")
    raise SystemExit("unknown engine")


out = S / "bench/raw" / engine
out.mkdir(parents=True, exist_ok=True)
rows = []
load0 = os.getloadavg()
for line in open(S / "bench" / QFILE):
    d = json.loads(line)
    c, cwd = cmd(d["q"])
    t = time.time()
    try:
        r = subprocess.run(c, cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
        rc, so, se = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        rc, so, se = 124, "", "TIMEOUT 600s"
    dt = round(time.time() - t, 2)
    (out / f"{d['id']}.stdout.txt").write_text(so)
    (out / f"{d['id']}.stderr.txt").write_text(se)
    rows.append({"id": d["id"], "rc": rc, "sec": dt})
    print(d["id"], rc, dt, flush=True)
(out / ("_timing.json" if QFILE == "questions.jsonl" else f"_timing_{QFILE}.json")).write_text(json.dumps(
    {"engine": engine, "load_start": load0, "load_end": os.getloadavg(), "rows": rows}, indent=1))
