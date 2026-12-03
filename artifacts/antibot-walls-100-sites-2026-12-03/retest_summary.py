#!/usr/bin/env python3
"""Same-minutes retest summary: headless vs windowed patchright Chrome on the 27 sites both headless Chromes failed.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · session S87974 · 2026-12-03
Input: retest-patchright-chrome-hl.jsonl and retest-patchright-chrome.jsonl (2 loads per site each,
run in parallel 16:07-16:16 UTC). Verdicts go through the same audit() as summarize100.py.
Output: loads passed, sites passing both loads, and the site lists, as in retest-summary.txt.
Does not: open any site or change any verdict beyond audit().
"""
import json, pathlib
import summarize100 as s

HERE = pathlib.Path(__file__).resolve().parent
ENGINES = ["patchright-chrome-hl", "patchright-chrome"]


def main():
    rows = {}
    for e in ENGINES:
        for ln in open(HERE / f"retest-{e}.jsonl"):
            r = json.loads(ln)
            r["verdict"], _ = s.audit(r)
            rows.setdefault(r["site"], {}).setdefault(e, []).append(r["verdict"])
    for e in ENGINES:
        loads = sum(len(v[e]) for v in rows.values())
        ok = sum(v[e].count("OK") for v in rows.values())
        both = sum(1 for v in rows.values() if v[e].count("OK") == 2)
        print(f"{e}: loads OK {ok}/{loads}, sites OK 2/2: {both}/{len(rows)}")
    print("headless 0/2 but window 2/2:", sorted(k for k, v in rows.items()
          if v["patchright-chrome-hl"].count("OK") == 0 and v["patchright-chrome"].count("OK") == 2))
    print("window 0/2:", sorted(k for k, v in rows.items() if v["patchright-chrome"].count("OK") == 0))


if __name__ == "__main__":
    main()
