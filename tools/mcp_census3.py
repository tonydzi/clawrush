#!/usr/bin/env python3
"""MCP census v3: "before / after" by calendar window (0 LLM).


Counting rule: one MCP call = one tool_use whose name starts
with mcp__; its cost = the input tokens (fresh + cache read + cache write) of the first model turn that
digests the tool result. Notes:
  * reads any folder of Claude Code session transcripts (default ~/.claude/projects; point --root at a folder with one subfolder per machine to merge several machines);
  * buckets every call by ITS OWN timestamp into named windows, so "last N files" no longer hides the date;
  * for scheduled routines also counts the WHOLE run (all model turns, deduplicated by message id),
    because a script that replaces MCP still costs Bash turns, and only the whole-run number is honest.

Usage:
  python3 mcp_census3.py --out out.json [--root DIR] \
      --window before=2026-10-13:2026-11-17 --window after=2026-11-18:2026-12-22
Window bounds are inclusive UTC dates. Sessions seen on several nodes are counted once (largest copy).
"""
import argparse
import collections
import datetime
import glob
import json
import os
import re
import sys

CMD = re.compile(r"<command-name>/?([\w:.-]+)</command-name>")
ROUTINE = re.compile(r'<scheduled-task name="([^"]+)"')
SCRIPT = re.compile(r"([\w-]+\.py)")
DEFAULT_ROOT = os.path.expanduser("~/.claude/projects")


def parse_windows(specs):
    wins = []
    for s in specs:
        name, rng = s.split("=", 1)
        a, b = rng.split(":", 1)
        wins.append((name, a, b))
    return wins


def bucket(ts, wins):
    day = (ts or "")[:10]
    for name, a, b in wins:
        if a <= day <= b:
            return name
    return None


def blank():
    return {"calls": 0, "turn_in": 0, "turn_out": 0, "res_chars": 0, "batchable": 0, "routine_calls": 0,
            "sessions": set(), "tools": collections.Counter()}


def rblank():
    return {"runs": set(), "mcp_calls": 0, "bash_calls": 0, "turns": 0, "in_fresh": 0, "in_cache_read": 0,
            "in_cache_write": 0, "out": 0, "scripts": collections.Counter(), "nodes": collections.Counter(),
            "days": set()}


def list_files(root, min_day):
    """One file per session id: the largest copy across nodes. Skip files last touched before min_day."""
    best = {}
    cutoff = datetime.datetime.strptime(min_day, "%Y-%m-%d").timestamp() - 86400
    nodes = [d for d in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, d))]
    for node in nodes:
        for f in glob.iglob(os.path.join(root, node, "**", "*.jsonl"), recursive=True):
            try:
                st = os.stat(f)
            except OSError:
                continue
            if st.st_mtime < cutoff:
                continue
            sid = os.path.basename(f)
            if sid not in best or st.st_size > best[sid][1]:
                best[sid] = (f, st.st_size, node)
    return best


def scan(path, sid, node, wins, agg, rout):
    skill = "-"
    routine = None
    first_user = True
    pending = {}
    awaiting = []
    last_tool_server = None
    seen_msg = set()
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with fh:
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            typ = o.get("type")
            if typ not in ("user", "assistant"):
                continue
            m = o.get("message") or {}
            if not isinstance(m, dict):
                continue
            c = m.get("content")
            ts = o.get("timestamp") or ""
            if typ == "user":
                txt = c if isinstance(c, str) else " ".join(
                    b.get("text", "") for b in (c or []) if isinstance(b, dict) and b.get("type") == "text")
                if txt:
                    mm = CMD.search(txt)
                    if mm:
                        skill = mm.group(1)
                    rm = ROUTINE.search(txt[:3000]) if first_user else None
                    if rm:
                        routine = rm.group(1)
                        skill = "task:" + routine
                    if first_user and txt.strip():
                        first_user = False
                if isinstance(c, list):
                    for b in c:
                        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                            key = pending.pop(b["tool_use_id"])
                            cc = b.get("content")
                            n = sum(len(x.get("text", "")) for x in cc if isinstance(x, dict)) \
                                if isinstance(cc, list) else len(str(cc or ""))
                            if key[0]:
                                agg[key]["res_chars"] += n
                            awaiting.append(key)
                continue
            # assistant
            u = m.get("usage") or {}
            w = bucket(ts, wins)
            mid = m.get("id")
            if routine and w and u and mid and mid not in seen_msg:
                seen_msg.add(mid)
                r = rout[(w, routine)]
                r["runs"].add(sid)
                r["turns"] += 1
                r["in_fresh"] += u.get("input_tokens") or 0
                r["in_cache_read"] += u.get("cache_read_input_tokens") or 0
                r["in_cache_write"] += u.get("cache_creation_input_tokens") or 0
                r["out"] += u.get("output_tokens") or 0
                r["nodes"][node] += 1
                r["days"].add(ts[:10])
            if awaiting and u:
                tin = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + \
                      (u.get("cache_creation_input_tokens") or 0)
                for key in awaiting:
                    if key[0]:
                        agg[key]["turn_in"] += tin // len(awaiting)
                        agg[key]["turn_out"] += (u.get("output_tokens") or 0) // len(awaiting)
                awaiting = []
            for b in c if isinstance(c, list) else []:
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                name = str(b.get("name", ""))
                if name == "Skill":
                    skill = str((b.get("input") or {}).get("skill", skill))
                    last_tool_server = None
                    continue
                if not name.startswith("mcp__"):
                    last_tool_server = None
                    if name == "Bash" and routine and w:
                        r = rout[(w, routine)]
                        r["bash_calls"] += 1
                        for s in set(SCRIPT.findall(str((b.get("input") or {}).get("command", "")))):
                            r["scripts"][s] += 1
                    continue
                parts = name.split("__")
                srv = parts[1] if len(parts) > 2 else name
                key = (w, "%s|%s" % (srv, skill))
                if w:
                    a = agg[key]
                    a["calls"] += 1
                    a["sessions"].add(sid)
                    a["tools"][parts[-1]] += 1
                    if routine:
                        a["routine_calls"] += 1
                        rout[(w, routine)]["mcp_calls"] += 1
                    if last_tool_server == srv:
                        a["batchable"] += 1
                last_tool_server = srv
                pending[b.get("id")] = key


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", action="append", required=True, help="name=YYYY-MM-DD:YYYY-MM-DD (inclusive, UTC)")
    a = ap.parse_args()
    wins = parse_windows(a.window)
    files = list_files(a.root, min(w[1] for w in wins))
    agg = collections.defaultdict(blank)
    rout = collections.defaultdict(rblank)
    per_node = collections.Counter()
    for sid, (path, _size, node) in files.items():
        per_node[node] += 1
        scan(path, sid, node, wins, agg, rout)
    out = {"root": a.root, "windows": {n: [x, y] for n, x, y in wins}, "files_scanned": len(files),
           "files_per_node": dict(per_node), "mcp": {}, "routines": {}}
    for (w, key), v in agg.items():
        out["mcp"].setdefault(w, {})[key] = {
            "calls": v["calls"], "turn_in": v["turn_in"], "turn_out": v["turn_out"], "res_chars": v["res_chars"],
            "batchable": v["batchable"], "routine_calls": v["routine_calls"], "sessions": len(v["sessions"]),
            "tools": dict(v["tools"].most_common(8))}
    for (w, name), v in rout.items():
        out["routines"].setdefault(w, {})[name] = {
            "runs": len(v["runs"]), "mcp_calls": v["mcp_calls"], "bash_calls": v["bash_calls"], "turns": v["turns"],
            "in_fresh": v["in_fresh"], "in_cache_read": v["in_cache_read"], "in_cache_write": v["in_cache_write"],
            "out": v["out"], "scripts": dict(v["scripts"].most_common(6)), "nodes": dict(v["nodes"]),
            "first_day": min(v["days"]) if v["days"] else None, "last_day": max(v["days"]) if v["days"] else None}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("ok files=%d mcp_keys=%d routine_keys=%d" % (len(files), len(agg), len(rout)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
