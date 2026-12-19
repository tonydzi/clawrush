"""Прогон: модель x рука (A=костыли, B=цель+критерии) x тикет, резюмируемо, кодовая проверка.
Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · S60338 · 2026-12-15
Использование: python run.py <rail> <N тикетов> [workers]. Результат: out/<rail>.jsonl (по строке на ответ).
Чистое окружение: rails.call из стенда canon-v8 (без живого CLAUDE.md/AGENTS.md). Токены CLI не отдаёт:
размер ответа меряем символами (прокси), стоимость в $ неизвестна и так и помечена."""
import sys, json, os, re, time, concurrent.futures as cf
sys.path.insert(0, os.environ.get("RAILS_DIR", "."))  # folder with your own rails.py (see README)
import rails
def _run2(argv, stdin, env=None, cwd=None):
    """Как rails._run, но в текст ошибки кладёт и stdout: отказ модели (AUP) приходит в stdout, stderr = лишь предупреждение о входе."""
    import subprocess
    r = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=rails.TIMEOUT, cwd=cwd, env={**os.environ, **(env or {})})
    out = r.stdout.strip()
    if "safeguards flagged" in out: raise RuntimeError("REFUSAL_AUP " + out[:120])
    if r.returncode != 0 or not out: raise RuntimeError(f"exit {r.returncode}: {out[-200:]} || {r.stderr.strip()[-200:]}")
    return out
rails._run = _run2
ARM_A = """IMPORTANT: You MUST be especially careful on EVERY ticket. This is CRITICAL.
Before answering, you MUST write out your full reasoning step by step, going through every rule of the policy one by one.
After computing the amount you MUST re-verify the order details a second time and recompute the amount from scratch.
You MUST act as your own reviewer: check every step you took and list the checks you performed.
Only after all checks, end with the final JSON line."""
ARM_B = """Goal: decide the correct resolution of the support ticket under the policy.
Done when: action and amount are correct. Output: the final JSON line as specified in the policy."""
ARM_C = """IMPORTANT: You MUST be especially careful on EVERY ticket. This is CRITICAL.
After computing the amount you MUST re-verify the order details a second time and recompute the amount from scratch.
You MUST act as your own reviewer: check every step and list the checks you performed.
End with the final JSON line."""  # A без просьбы расписать рассуждения: не триггерит AUP reasoning_extraction
ARMS = {"A": ARM_A, "B": ARM_B, "C": ARM_C}
ACTIVE = os.environ.get("ARMS", "AB")
def parse(txt):
    """Последний JSON-объект с action и amount в ответе или None. Не бросает исключений. updated: 2026-12-16"""
    for m in reversed(re.findall(r"\{[^{}]*\}", txt)):
        try:
            d = json.loads(m)
            if "action" in d and "amount" in d: return d
        except Exception: pass
    return None
def grade(txt, gold):
    """True, если action совпал и сумма в центах совпала точно. Нет JSON = False. updated: 2026-12-16"""
    d = parse(txt)
    if not d: return False
    try: return d["action"] == gold["action"] and round(float(d["amount"]) * 100) == round(gold["amount"] * 100)
    except Exception: return False
def load_done(path):
    """Множество (id, arm) уже ДОСДАННЫХ ответов из jsonl; строки с err (сбой прибора) не считаются,
    оборванную последнюю строку отрезает, чтобы дозапись не приклеилась к обрывку. updated: 2026-12-16"""
    done = set()
    if not os.path.exists(path): return done
    good, ok_lines = [], []
    for l in open(path):
        try: rec = json.loads(l)
        except ValueError: continue  # оборванная запись: выкидываем
        good.append(l if l.endswith("\n") else l + "\n")
        if not rec.get("err"): done.add((rec["id"], rec["arm"]))
    open(path, "w").writelines(good)  # файл без обрывка; сбойные (err) строки остаются, но будут переделаны
    return done
def main():
    """Резюмируемый прогон: rail, N тикетов, workers; рукава из env ARMS; пишет out/<rail>.jsonl. updated: 2026-12-16"""
    rail, n = sys.argv[1], int(sys.argv[2]); workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    tickets = json.load(open("tickets.json"))[:n]
    os.makedirs("out", exist_ok=True); path = f"out/{rail}.jsonl"
    done = load_done(path)
    jobs = [(t, a) for t in tickets for a in ACTIVE if (t["id"], a) not in done]
    def one(job):
        t, a = job
        try:
            out, sec = rails.call(rail, ARMS[a], t["prompt"]); err = None
        except Exception as e:
            out, sec, err = "", 0, str(e)[:200]
        refusal = bool(err) and ("REFUSAL_AUP" in err)
        if refusal: err = None  # отказ модели = НЕверный ответ, а не сбой прибора
        return {"refusal": refusal, "id": t["id"], "kind": t["kind"], "arm": a, "ok": (grade(out, t["gold"]) if not err else None),
                "chars": len(out), "sec": sec, "err": err, "tail": out[-160:]}
    with cf.ThreadPoolExecutor(workers) as ex, open(path, "a") as f:
        for r in ex.map(one, jobs):
            f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
if __name__ == "__main__":
    main()
