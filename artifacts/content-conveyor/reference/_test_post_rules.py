#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test_post_rules.py - сторож одной двери X: post_rules + воронка папок робота (anton 17.11, Z98927).
Пишет только во временную папку. Красное доказано на копии без проверки ссылок (red_proof)."""
import json
import os
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="post_rules_")
os.environ["X_OUTBOX_DIR"] = os.path.join(T, "x-outbox")
os.environ["X_PUBLISHER_DB"] = os.path.join(T, "db.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import post_rules  # noqa: E402
import x_publisher as xp  # noqa: E402

fails = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


root = xp.drop_dir()
os.makedirs(os.path.join(root, "_media"), exist_ok=True)


def card(text, **over):
    d = {"id": xp.norm_id(text), "text": text, "ts": time.time(), "origin": "T", "session": "S",
         "closes": "", "gates": {"lint": "PASS", "slop": "PASS"}, "no_image": "test"}
    d.update(over)
    xp.atomic_write(os.path.join(root, d["id"] + ".json"), d)
    return d["id"]


def where(pid):
    for f in ("", xp.APPROVED, xp.SENT, xp.REJECTED):
        p = os.path.join(root, f, pid + ".json")
        if os.path.isfile(p):
            return f or "root", json.load(open(p, encoding="utf-8"))
    return None, {}


# сторож
check("ссылка в теле = отказ", post_rules.check("x", "code at github.com/tonydzi/x"))
check("голый домен = отказ", post_rules.check("x", "see tonydzi.github.io today"))
check("ссылка в ответе = отказ", post_rules.check("x", "ok text", reply="https://x.y/z"))
check("link in bio = можно", post_rules.check("x", "Code and logs: link in bio") == [])
check("пусто = отказ", post_rules.check("x", "  "))
check("281 знак = отказ", post_rules.check("x", "a" * 281))
check("робот и сторож = один словарь", xp.URL_RE is post_rules.URL_RE)
check("панель: голый anton.life = отказ", post_rules.check("x", "checkout anton.life today"))
check("панель: a@b.com/путь = ссылка", post_rules.has_link("See contact@example.com/foo.html"))
check("e-mail без пути не ссылка", not post_rules.has_link("write me at a.b+x@example.com please"))

c = xp.connect()
a = card("A clean post. Code and logs: link in bio")
b = card("A post that sneaks a link github.com/tonydzi into the body")
r = card("A clean post with a dirty reply under it", reply="Code: https://github.com/tonydzi")
w = card("A clean post still waiting for its picture", no_image=None)
moved = xp.route(c)
check("чистый пост -> 2-approved", where(a)[0] == xp.APPROVED)
check("ссылка в теле -> 4-rejected с причиной", where(b)[0] == xp.REJECTED and "url_in_body" in where(b)[1].get("rejected", ""))
check("ответ со ссылкой вырезан, пост живёт", where(r)[0] == xp.APPROVED and where(r)[1].get("reply") == "")
check("без картинки ждёт во входящих", where(w)[0] == "root")
_rb = os.path.join(root, "_receipts", b + ".json")
check("квитанция отказа для узла-источника", os.path.isfile(_rb) and json.load(open(_rb)).get("status") == "rejected")

open(os.path.join(root, xp.MANUAL_FLAG), "w").close()
m = card("A post written while Anton wants to approve by hand")
xp.route(c)
check("MANUAL: ждёт руки во входящих", where(m)[0] == "root")
os.remove(os.path.join(root, xp.MANUAL_FLAG))

# панель 17.11: карточку положили прямо в 2-approved мимо route (руками или чужим кодом)
_long = "x" * 281
_lid = xp.norm_id(_long)
xp.atomic_write(os.path.join(root, xp.APPROVED, _lid + ".json"),
                {"id": _lid, "text": _long, "gates": {"lint": "PASS", "slop": "PASS"}, "no_image": "t"})
xp.ingest(c)
check("мимо route в 2-approved: длинный = rejected на складе",
      (c.execute("SELECT status FROM posts WHERE id=?", (_lid,)).fetchone() or [None])[0] == "rejected")
check("склад робота берёт только из 2-approved",
      {x[0] for x in c.execute("SELECT id FROM posts WHERE status='queued'")} == {a, r})
c.execute("UPDATE posts SET status='posted' WHERE id=?", (a,))
xp.write_receipt(a, {"status": "posted", "url": "https://x.com/Tony_Stef_/status/1", "tweet_id": "1"})
xp.route(c)
check("опубликованный -> 3-sent с адресом", where(a)[0] == xp.SENT and where(a)[1].get("url", "").endswith("/1"))

# anton 18.11: единый призыв «ссылка в био или в личке», «ссылка в первом комментарии» = отказ
import post_rules as _pr
_c = _pr.x_cta("New tool shipped. Link in first comment")
check("x_cta: 'link in first comment' вырезан", "comment" not in _c.lower() and _c.endswith(_pr.X_CTA_EN))
_c2 = _pr.x_cta("Сравнили 6 LLM, вердикт: граф нужен. Сами исследования и синтез — в комментариях.")
check("x_cta: '— в комментариях' вырезан", "коммент" not in _c2 and _c2.endswith(_pr.X_CTA_RU))
_c3 = _pr.x_cta("Benchmarks done, links below")
check("x_cta: 'links below' вырезан", "below" not in _c3 and _c3.endswith(_pr.X_CTA_EN))
_c4 = _pr.x_cta("Новый инструмент. Ссылка в первом комментарии")
check("x_cta: 'ссылка в первом комментарии' вырезана", "коммент" not in _c4 and _c4.endswith(_pr.X_CTA_RU))
check("x_cta: 👇 в обычном посте текст не съедает", _pr.x_cta("Results of our six-LLM benchmark on graph memory 👇 graph wins").startswith("Results of our six-LLM"))
check("X: чистый пост без CTA проходит", _pr.check("x", "Shipped a memory layer for agents today") == [])
_e = _pr.x_cta("Shipped a memory layer for agents today")
check("x_cta EN: призыв в конце", _e.endswith(_pr.X_CTA_EN))
_r = _pr.x_cta("Сегодня выпустил слой памяти для агентов")
check("x_cta RU: русский призыв", _r.endswith(_pr.X_CTA_RU))
_o = _pr.x_cta("Shipped it. Code and logs: link in bio")
check("x_cta: старая фраза заменена, не задвоена", _o.lower().count("link in bio") == 1 and _o.endswith(_pr.X_CTA_EN))
check("x_cta: уже есть призыв = без изменений", _pr.x_cta(_e) == _e)
_l = "y" * 270
check("x_cta: не влезает = текст как есть, ≤280", _pr.x_cta(_l) == _l)
check("x_cta: результат проходит сторож", _pr.check("x", _e) == [] and _pr.check("x", _o) == [])

print("\n" + ("ЗЕЛЁНЫЙ: 0 провалов" if not fails else "КРАСНЫЙ: %d провалов" % len(fails)))
sys.exit(1 if fails else 0)
