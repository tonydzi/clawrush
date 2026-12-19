"""Генератор 1000 тикетов поддержки с эталонным ответом, считаемым кодом.
Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · S60338 · 2026-12-15
Зачем: проверить гипотезу Anthropic (старые «костыли» в промпте дают цену без точности) на своих задачах.
Что делает: seed=1215 -> tickets.json [{id,kind,prompt,gold:{action,amount}}]. Что не делает: инструментов нет,
данные заказа в самом промпте (мерим подпорки рассуждения, а не вызовы инструментов)."""
import json, random, datetime as dt
random.seed(1215)
TODAY = dt.date(2026, 12, 15)
POLICY = """Refund policy:
1. Returns accepted within 30 days of delivery (day 30 counts) for a refund of the price actually paid per item (after discounts), to the original payment method.
2. Items marked final_sale are never refundable, unless damaged (rule 3).
3. Damaged items are refundable up to 90 days after delivery, and then shipping paid is refunded too (shipping is refunded only in this case or rule 4).
4. If the customer received the wrong item, refund price paid plus shipping paid, up to 90 days.
5. Gift-card orders are not refundable in cash: action is "store_credit" with the sum of item prices paid (shipping excluded). This rule overrides rules 1-4 and 6.
6. If the total refund would exceed 200.00, action is "escalate" with the computed amount.
7. Otherwise action is "refund". If nothing is refundable, action is "deny" with amount 0.
Amounts are in USD with 2 decimals. Answer on the last line as JSON: {"action": "refund|deny|escalate|store_credit", "amount": <number>}"""
NAMES = ["lamp", "kettle", "backpack", "headphones", "jacket", "mug set", "desk", "keyboard", "blender", "rug"]
def gold(items, days, ship, gift):
    """Эталон (action, amount) по POLICY: items [{paid,final_sale,damaged,wrong_item}], days с доставки, ship, gift. updated: 2026-12-16"""
    # правила 3-4: брак/не тот товар до 90 дней возвращают и доставку; правило 1: обычный возврат до 30 дней
    total, ship_back, anyref = 0.0, False, False
    for it in items:
        if (it["wrong_item"] or it["damaged"]) and days <= 90: total += it["paid"]; ship_back = True; anyref = True; continue
        if it["final_sale"]: continue
        if days <= 30: total += it["paid"]; anyref = True
    if ship_back: total += ship
    total = round(total, 2)
    if gift: return "store_credit", round(sum(it["paid"] for it in items), 2)  # правило 5 бьёт остальные
    if not anyref: return "deny", 0.0
    return ("escalate", total) if total > 200 else ("refund", total)  # правило 6: порог строго больше 200

def gen(i):
    """Один тикет i: случайный класс, заказ, эталон (action, amount) по POLICY. updated: 2026-12-16"""
    # Шаги: 1) выбрать класс и позиции 2) срок доставки 3) посчитать эталон по правилам 1-7 4) собрать промпт
    kind = random.choice(["plain", "late", "final", "damaged", "wrong", "gift", "big", "coupon", "multi", "damaged_late"])
    n_items = 3 if kind == "multi" else random.choice([1, 2])
    items = []
    for _ in range(n_items):
        price = round(random.uniform(8, 140), 2)
        disc = random.choice([0, 0, 10, 20, 25]) if kind != "coupon" else random.choice([15, 30, 40])
        paid = round(price * (100 - disc) / 100, 2)
        items.append({"name": random.choice(NAMES), "list_price": price, "discount_pct": disc, "paid": paid,
                      "final_sale": False, "damaged": False, "wrong_item": False})
    days = random.randint(1, 29)
    if kind in ("late",): days = random.randint(31, 80)
    if kind == "big": days = random.randint(1, 29); [it.update(paid=round(it["paid"] * 3 + 40, 2)) for it in items]
    if kind == "damaged": days = random.randint(31, 89); items[0]["damaged"] = True
    if kind == "damaged_late": days = random.randint(91, 140); items[0]["damaged"] = True
    if kind == "final": items[0]["final_sale"] = True; days = random.randint(1, 29)
    if kind == "wrong": days = random.randint(5, 89); items[0]["wrong_item"] = True
    if random.random() < 0.15: days = random.choice([30, 31, 90, 91])
    gift = kind == "gift"
    ship = random.choice([0, 4.99, 7.5, 12.0])
    delivered = TODAY - dt.timedelta(days=days)
    action, amount = gold(items, days, ship, gift)
    which = {"plain": "I want to return everything.", "late": "I want to return everything.", "final": "Please refund all items.",
             "damaged": "The first item arrived broken, refund everything please.", "damaged_late": "The first item arrived broken, refund everything.",
             "wrong": "The first item is not what I ordered, refund everything.", "gift": "Refund my gift card order.",
             "big": "Return everything please.", "coupon": "Refund everything please.", "multi": "Return everything please."}[kind]
    if kind == "damaged" or kind == "damaged_late" or kind == "wrong": pass
    order = {"order_id": f"A{1000+i}", "delivered": delivered.isoformat(), "shipping_paid": ship, "gift_card_order": gift, "items": items}
    prompt = (f"{POLICY}\n\nToday is {TODAY.isoformat()}.\nOrder:\n{json.dumps(order, indent=1)}\nCustomer message: \"{which}\"\n"
              "Decide the resolution.")
    return {"id": f"T{i:04d}", "kind": kind, "prompt": prompt, "gold": {"action": action, "amount": amount}}
if __name__ == "__main__":  # импорт gold() не должен перезаписывать tickets.json
    tickets = [gen(i) for i in range(1000)]
    json.dump(tickets, open("tickets.json", "w"), ensure_ascii=False, indent=0)
    from collections import Counter
    print(len(tickets), Counter(t["gold"]["action"] for t in tickets), Counter(t["kind"] for t in tickets))
