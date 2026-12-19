"""Сводка out/*.jsonl: по модели и руке: n, точность, символов ответа, отказы AUP. Парный тест по тикетам (McNemar, точный).
Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · S60338 · 2026-12-15"""
import json, glob, math
def mcn(b, c):
    """Точный двусторонний тест Мак-Немара (знаков) для несовпавших пар b и c. updated: 2026-12-16"""
    n = b + c
    if n == 0: return 1.0
    k = min(b, c); return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
print("model | arm A (костыли): n ok chars ref | arm B (цель): n ok chars | A-only-right/B-only-right p")
for p in sorted(glob.glob("out/*.jsonl")):
    rs = [json.loads(l) for l in open(p)]
    d = {}
    for r in rs: d.setdefault(r["id"], {})[r["arm"]] = r
    def st(a):
        x = [r for r in rs if r["arm"] == a and not r["err"]]
        ref = sum(1 for r in x if r.get("refusal"))
        return len(x), sum(1 for r in x if r["ok"]) / max(1, len(x)), sum(r["chars"] for r in x) // max(1, len(x)), ref
    for X in "AC":
        if not any(r["arm"] == X for r in rs): continue
        a, b = st(X), st("B")
        pr = [v for v in d.values() if X in v and "B" in v and not v[X]["err"] and not v["B"]["err"]]
        bo = sum(1 for v in pr if v[X]["ok"] and not v["B"]["ok"]); co = sum(1 for v in pr if v["B"]["ok"] and not v[X]["ok"])
        print(f"{p[4:-6]} | {X} n={a[0]} ok={a[1]:.3f} ch={a[2]} ref={a[3]} | B n={b[0]} ok={b[1]:.3f} ch={b[2]} | pairs={len(pr)} {X}only/Bonly={bo}/{co} p={mcn(bo,co):.3f}")
