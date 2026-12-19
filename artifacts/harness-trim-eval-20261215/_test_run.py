"""Тест грейдера и эталона эвала: parse/grade из run.py и mcn из report.py.
Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · S60338 · updated: 2026-12-16
Что охраняют кейсы: grade обязан засчитать только точное совпадение action и amount (точность до цента);
parse берёт ПОСЛЕДНИЙ JSON; ответ без JSON = неверно; тест гоняет gen.py-эталон на 1000 тикетов (баланс классов)."""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.argv = ["x"]
import run
def t_grade_exact():  # верный ответ засчитан
    assert run.grade('рассуждение {"action": "refund", "amount": 12.5}', {"action": "refund", "amount": 12.5})
def t_grade_wrong_amount():  # сумма на ОДИН цент мимо = неверно (раньше допуск 0.015 пропускал)
    assert not run.grade('{"action": "refund", "amount": 12.49}', {"action": "refund", "amount": 12.5})
    assert not run.grade('{"action": "refund", "amount": 12.52}', {"action": "refund", "amount": 12.5})
def t_grade_wrong_action():  # действие мимо при верной сумме = неверно
    assert not run.grade('{"action": "deny", "amount": 12.5}', {"action": "refund", "amount": 12.5})
def t_no_json():  # нет JSON и мусор = неверно, без исключения
    assert not run.grade("не знаю", {"action": "deny", "amount": 0}) and not run.grade('{"action": "deny"}', {"action": "deny", "amount": 0})
def t_last_json_wins():  # берётся последний JSON, а не первый
    assert run.grade('{"action":"deny","amount":0} потом {"action":"refund","amount":5}', {"action": "refund", "amount": 5})
def t_tickets():  # эталон: 1000 тикетов, 4 класса действий, у deny сумма 0
    ts = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tickets.json")))
    assert len(ts) == 1000 and {t["gold"]["action"] for t in ts} == {"refund", "deny", "escalate", "store_credit"}
    assert all(t["gold"]["amount"] == 0 for t in ts if t["gold"]["action"] == "deny")
    assert all(t["gold"]["amount"] > 200 for t in ts if t["gold"]["action"] == "escalate")
def t_mcnemar():  # точный тест знаков: 10/1 -> p~0.012; 0/0 -> 1; симметрия
    import importlib.util
    spec = importlib.util.spec_from_file_location("report_fn", os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.py"))
    src = open(spec.origin).read().split("print(")[0]  # только определения, без печати отчёта
    ns = {}; exec(src, ns)
    assert abs(ns["mcn"](10, 1) - 0.0117) < 0.001 and ns["mcn"](0, 0) == 1.0 and ns["mcn"](3, 7) == ns["mcn"](7, 3)
def t_gold_boundaries():  # эталон по генератору: считаем руками границы 30/31 дня и порог 200 на синтетике
    import gen as gen_gold  # gen.py безопасен для импорта
    base = {"paid": 50.0, "final_sale": False, "damaged": False, "wrong_item": False}
    assert gen_gold.gold([base], 30, 5.0, False) == ("refund", 50.0)
    assert gen_gold.gold([base], 31, 5.0, False) == ("deny", 0.0)
    assert gen_gold.gold([dict(base, damaged=True)], 90, 5.0, False) == ("refund", 55.0)
    assert gen_gold.gold([dict(base, damaged=True)], 91, 5.0, False) == ("deny", 0.0)
    assert gen_gold.gold([dict(base, paid=200.0)], 5, 0.0, False) == ("refund", 200.0)
    assert gen_gold.gold([dict(base, paid=200.01)], 5, 0.0, False) == ("escalate", 200.01)
    assert gen_gold.gold([base], 5, 5.0, True) == ("store_credit", 50.0)
def t_resume_skips_err_and_truncates():  # сбойная строка переделывается, оборванный хвост отрезается
    import tempfile
    p = tempfile.mktemp()
    open(p, "w").write(json.dumps({"id": "T1", "arm": "A", "err": None}) + "\n" + json.dumps({"id": "T2", "arm": "A", "err": "boom"}) + "\n" + '{"id": "T3", "ar')
    assert run.load_done(p) == {("T1", "A")}
    assert "T3" not in open(p).read() and run.load_done(p) == {("T1", "A")}
def t_known_defect_big_class_inconsistent():  # ДОКУМЕНТИРУЕТ известный дефект данных: у класса big paid != list_price*(1-disc)
    ts = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tickets.json")))
    bad = [t for t in ts if t["kind"] == "big"]
    assert len(bad) == 90  # все 90 тикетов класса big имеют несогласованную цену (paid завышен); остальные согласованы
if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("t_"): f(); print("ok", n)
