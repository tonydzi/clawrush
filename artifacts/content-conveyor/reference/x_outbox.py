#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""x_outbox.py - склад постов X: LLM кладёт пост одной командой, публикует робот.

ПАСПОРТ (§5.8)
  зачем:    приказ Антона 23.10.2026 «LLM не бэкенд» (Библия reglament-llm-ne-bekend-sklad-
            i-robot-bez-tokenov). LLM больше НЕ публикует в X сама: кладёт на склад и уходит.
  вход:     текст поста (--text/--file) от любой сессии любого узла флота.
  гейты:    retro_x_post.lint (формальные FAIL: длина X, ссылка, тире, хэштеги, продажа,
            мы-голос) + content-factory/slop_gate.py --tier teaser --channel x. Любой FAIL =
            на склад не попадает (rc 2). Дубль текста = та же карточка (rc 0, duplicate).
  выход:    карточка $MACHINE_BUS_DIR/x-outbox/<id>.json (синкается Syncthing на robot-node,
            там её забирает робот x_publisher.py). id = sha256 нормализованного текста.
  обратно:  reconcile читает x-outbox/_receipts/*.json и пишет на ЭТОМ узле строку
            `record --closes` в ~/.claude/retro_x_lane.jsonl (+ posted в pub_registry, если
            он есть), один раз на URL. Зовётся сам из enqueue/status/migrate.
  картинка: ВСЕГДА (anton 29.10, H38507): --image своя или x_post_image.py рисует случайным
            стилем -> x-outbox/_media/<id>.png; узел не нарисовал = пост на складе без
            картинки (image_pending), робот его не шлёт до PNG, рисует backfill хаба
            (12.11 P12717); image_fail остался только для битой СВОЕЙ --image.
            --defer-image "причина" (A14846 10.11, laptop-2): принять без рисования,
            картинку дорисует backfill, робот без PNG не публикует.
  кто зовёт: сессии (/retro 4-bird, /publish-twitter-post), x_outbox.py migrate для старых парковок.
  что ломается: нет шины -> rc 3, текст не потерян (пиши park). slop_gate не найден ->
            FAIL-CLOSED, на склад не кладём.
  рельса:   нет (0 LLM). Сторож: _test_x_outbox.py.

USAGE
  x_outbox.py enqueue --text "..." [--session A31158] [--closes <slug парковки>]
  x_outbox.py status            # карточки, квитанции, что открыто
  x_outbox.py reconcile         # квитанции робота -> record --closes в полосу этого узла
  x_outbox.py migrate [--apply] # открытые парковки полосы -> склад (только PASS)
  x_outbox.py void --id ID --reason "..."   # снять с публикации (квитанция void, без удаления)
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import x_publisher as xp  # noqa: E402  общий norm_id / drop_dir / atomic_write

SLOP = os.environ.get("X_SLOP_GATE") or os.path.join(
    xp._machine_env("IMPORTS_ROOT") or os.path.join(xp.HOME, "Obsidian", "_imports"),
    "content-factory", "slop_gate.py")
REGISTRY = os.path.join(os.path.dirname(SLOP), "registry", "pub_registry.py")


def _rx():
    spec = importlib.util.spec_from_file_location("retro_x_post", os.path.join(HERE, "retro_x_post.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.LEDGER = xp.LANE
    return m


def gates(text):
    """-> (lint_verdict, slop_verdict, причины FAIL). Нет прибора = FAIL (fail-closed)."""
    why = []
    lint = _rx().lint(text)
    why += lint["fails"]
    slop = "FAIL"
    if not os.path.isfile(SLOP):
        why.append("slop_gate не найден: " + SLOP)
    else:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.write(text)
        try:
            out = subprocess.run([sys.executable, SLOP, "--file", fh.name, "--tier", "teaser",
                                  "--channel", "x", "--json"], capture_output=True, text=True, timeout=60)
            res = json.loads(out.stdout or "{}")
            # WARN = прошёл с замечаниями (ok=true, exit 1); склад пускает только ok и не FAIL.
            slop = "PASS" if res.get("ok") is True and res.get("verdict") != "FAIL" else "FAIL"
            why += ["slop " + f["rule"] + ": " + f["detail"]
                    for f in res.get("findings", []) if f.get("level") in ("FAIL", "HARD-BLOCK")]
        except (subprocess.SubprocessError, ValueError) as e:
            why.append("slop_gate упал: %s" % type(e).__name__)
        finally:
            os.unlink(fh.name)
    return lint["verdict"], slop, why


MAKE_IMAGE = None  # подмена в стороже; по умолчанию x_post_image.make (Codex image_gen)


def _make_image(text, out, style=None):
    if MAKE_IMAGE:
        return MAKE_IMAGE(text, out, style)
    import x_post_image
    return x_post_image.make(text, out, style)


# Призыв в каждом посте (anton 06.11.2026, P31619): ссылка и call to action уходят ПЕРВЫМ
# РЕПЛАЕМ (X режет охват за ссылку в теле). Свой реплай без ссылки на GitHub получает её.
CTA_LINK = getattr(xp, "CTA_LINK", "https://github.com/tonydzi")  # источник: x_publisher.py
DEFAULT_REPLY = getattr(xp, "DEFAULT_REPLY", "The code is open on GitHub: " + CTA_LINK +
                        " . Star it or fork it if it helps you.")


def cta_reply(reply=None):
    """anton 16.11.2026 (повтор 17.11, Z98927): в X ссылок нет никогда, ни в посте, ни в ответе.
    Ответ-призыв со ссылкой (06.11) отменён: карточка несёт ответ только без ссылки, иначе пусто.
    Призыв в теле поста = «link in bio» (ссылки на GitHub живут в био @Tony_Stef_)."""
    reply = (reply or "").strip()
    if not reply or getattr(xp, "post_rules", None) is None or xp.post_rules.has_link(reply):
        return ""
    return reply


def _park_image_fail(ddir, card, reason):
    """Сбой рисования не теряет пост (06.11 Z96665, слито во флот 10.11 H90266): карточка ложится
    в _image_failed/<id>.json с причиной, робот её не берёт (не в корне склада), повтор = retry."""
    pdir = os.path.join(ddir, "_image_failed")
    os.makedirs(pdir, exist_ok=True)
    pcard = os.path.join(pdir, card["id"] + ".json")
    xp.atomic_write(pcard, dict(card, image_fail=reason, failed_ts=time.time()))
    return {"ok": False, "status": "image_fail", "id": card["id"], "parked": pdir, "card": pcard, "why": [reason]}


def _queue_bare(ddir, path, card, pend, dst, reason):
    """Узел не смог нарисовать (12.11 P12717, класс x-outbox-image-gen-fail, 10 случаев с 03.11):
    пост встаёт на склад БЕЗ image и БЕЗ no_image. Такую карточку робот не публикует, пока нет
    _media/<id>.png (require_image), а рисует её задача хаба «X Post Image Backfill»
    (x_post_image.py backfill). Правило «картинка всегда» цело, склад не заложник рельсы узла."""
    try:  # огрызок PNG робот принял бы за готовую картинку; backfill сюда не пишет, пока
        os.remove(dst)  # карточки нет в корне склада, так что чужой готовой картинки тут быть не может
    except OSError:
        pass
    if os.path.exists(dst):  # огрызок не снялся: на склад нельзя, робот отправил бы его как картинку
        return _park_image_fail(ddir, card, reason + " | огрызок PNG не удалился: " + dst)
    card["image_pending"] = reason
    xp.atomic_write(path, card)
    try:
        os.remove(pend)
    except OSError:
        pass
    return {"ok": True, "status": "queued", "id": card["id"], "card": path, "image": None,
            "image_style": None, "image_pending": reason,
            "note": "картинку узел не нарисовал; пост ждёт дорисовки (x_post_image.py backfill), "
                    "повторять с --no-image НЕ нужно"}


def retry(limit=1):
    """Дорисовать отложенные в _image_failed (старые первыми). Успех = карточка на складе."""
    pdir = os.path.join(xp.drop_dir(), "_image_failed")
    cards, out = [], []
    for n in (os.listdir(pdir) if os.path.isdir(pdir) else []):
        if n.endswith(".json"):
            try:
                with open(os.path.join(pdir, n), encoding="utf-8") as fh:
                    cards.append(json.load(fh))
            except (OSError, ValueError):  # битая парковка = провал вслух, не «очередь пуста»
                out.append({"id": n[:-5], "status": "unreadable", "why": [os.path.join(pdir, n)]})
    for c in sorted(cards, key=lambda c: c.get("ts") or 0)[:max(0, limit)]:
        r = enqueue(c.get("text", ""), c.get("session", ""), c.get("closes", ""), origin=c.get("origin"),
                    reply=c.get("reply"))
        if r.get("status") == "duplicate":  # тот же пост уже на складе: парковка устарела
            pc = os.path.join(pdir, str(c.get("id")) + ".json")
            if os.path.isfile(pc):
                os.remove(pc)
        out.append({"id": c.get("id"), "status": r.get("status"), "why": r.get("why")})
    return {"waiting": len(cards) + len([o for o in out if o["status"] == "unreadable"]), "done": out}


def enqueue(text, session="", closes="", origin=None, image=None, no_image=None, style=None,
            reply=None, defer_image=None):
    """Пост на склад ВСЕГДА с картинкой (anton 29.10, H38507): своя --image, иначе рисуем
    случайным стилем. Без картинки только явный no_image="причина".
    defer_image="причина" (A14846 10.11, приказ «публикуй быстрее все черновики»): карточка
    принимается сразу, без рисования (гейты текста те же); картинку дорисует
    x_post_image.py backfill (launchd com.anton.x-image-backfill), а робот x_publisher
    карточку без PNG не публикует (require_image, route._has_image). Слито с посылкой
    x-one-door-20261117-r2 на laptop-2 27.11 (груз этой ветки не знал)."""
    text = (text or "").strip()
    lint, slop, why = gates(text)
    if lint != "PASS" or slop != "PASS":
        return {"ok": False, "status": "gate_fail", "lint": lint, "slop": slop, "why": why}
    pid = xp.norm_id(text)
    ddir = xp.drop_dir()
    if not os.path.isdir(os.path.dirname(ddir)):
        return {"ok": False, "status": "no_bus", "why": ["нет шины " + os.path.dirname(ddir)]}
    path = os.path.join(ddir, pid + ".json")
    # The publisher moves cards out of the inbox. A stale retry must not
    # regenerate or remove the image of a card it already accepted.
    stages = ("", xp.APPROVED, xp.SENT, xp.REJECTED)
    if any(os.path.exists(os.path.join(ddir, stage, pid + ".json")) for stage in stages) or xp.receipt_blocks(pid):
        return {"ok": True, "status": "duplicate", "id": pid}
    card = {"id": pid, "text": text, "ts": time.time(), "origin": origin or xp.NODE,
            "session": session, "closes": closes, "gates": {"lint": lint, "slop": slop},
            "reply": cta_reply(reply)}
    if no_image:
        card["no_image"] = no_image
    elif defer_image and not image:
        card["image_deferred"] = defer_image  # ни image, ни no_image: backfill подхватит
    else:
        rel = "_media/%s.png" % pid
        dst = os.path.join(ddir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # Карточка паркуется ДО рисования (10.11 H90266): сессию, убитую посреди рисования
        # (rc=124 за 240 с, H73121), пост не теряет; повтор = `retry` или enqueue того же текста.
        pend = _park_image_fail(ddir, card, "рисуется: не дождались конца (сессия прервана?)")["card"]
        try:
            if image:
                import shutil
                shutil.copyfile(image, dst)
                meta = {"style": style or "own"}
            else:
                meta = _make_image(text, dst, style)
        except Exception as e:  # noqa: BLE001
            if image:  # своя картинка не прочлась: ошибка вызывающего, дорисовка её не вылечит
                return _park_image_fail(ddir, card, "картинка: %s" % e)
            return _queue_bare(ddir, path, card, pend, dst, "картинка: %s" % e)
        if not os.path.isfile(dst) or os.path.getsize(dst) < 1000:
            if image:
                return _park_image_fail(ddir, card, "картинка пустая: " + dst)
            return _queue_bare(ddir, path, card, pend, dst, "картинка пустая: " + dst)
        card.update(image=rel, image_style=meta.get("style"))
        xp.atomic_write(path, card)
        try:
            os.remove(pend)  # своя парковка этого же вызова: пост уже на складе
        except OSError:  # параллельный retry уже снял
            pass
        return {"ok": True, "status": "queued", "id": pid, "card": path,
                "image": card.get("image"), "image_style": card.get("image_style")}
    xp.atomic_write(path, card)
    return {"ok": True, "status": "queued", "id": pid, "card": path,
            "image": card.get("image"), "image_style": card.get("image_style"),
            "image_deferred": card.get("image_deferred")}


def receipts():
    d = os.path.join(xp.drop_dir(), "_receipts")
    out = {}
    if os.path.isdir(d):
        for n in os.listdir(d):
            if n.endswith(".json"):
                try:
                    with open(os.path.join(d, n), encoding="utf-8") as fh:
                        r = json.load(fh)
                    out[r.get("id") or n[:-5]] = r
                except (OSError, ValueError):
                    pass
    return out


def reconcile():
    """Квитанции posted -> record --closes в полосу ЭТОГО узла, один раз на URL."""
    rx = _rx()
    have = {r.get("url") for r in rx._all_rows() if r.get("op") == "record"}
    wrote = 0
    for pid, r in receipts().items():
        if r.get("status") != "posted" or not r.get("url") or r["url"] in have:
            continue
        if r.get("origin") and r["origin"] != xp.NODE:
            continue  # чужая парковка закрывается на своём узле
        xp.lane_record({"url": r["url"], "session": r.get("session"), "closes": r.get("closes")})
        if os.path.isfile(REGISTRY) and not r.get("registry"):  # робот уже записал (с 27.10)
            subprocess.run([sys.executable, REGISTRY, "posted", "--id", "x-" + pid,
                            "--platform", "x_en", "--url", r["url"]], capture_output=True, timeout=60)
        have.add(r["url"])
        wrote += 1
    return wrote


def migrate(apply=False, session=""):
    """Открытые парковки полосы -> склад. FAIL остаётся парковкой с пометкой, не удаляется."""
    rx = _rx()
    res = {"pass": [], "fail": []}
    for p in sorted(rx._open_parks(rx._all_rows()), key=lambda r: r.get("ts", 0)):
        text, slug = (p.get("text") or "").strip(), p.get("slug")
        lint, slop, why = gates(text)
        item = {"slug": slug, "lint": lint, "slop": slop, "why": why[:3], "chars": len(text)}
        if lint == "PASS" and slop == "PASS":
            if apply:
                item["enqueue"] = enqueue(text, session=p.get("session") or session, closes=slug)
            res["pass"].append(item)
        else:
            if apply:
                # Пометка, не удаление: отдельная строка op=gate_hold, парковка остаётся открытой.
                rx._append({"ts": int(time.time()), "op": "gate_hold", "slug": slug,
                            "lint": lint, "slop": slop, "why": why[:3], "node": xp.NODE,
                            "by": "x_outbox.migrate " + session})
            res["fail"].append(item)
    return res


def void(pid, reason):
    """Снять карточку с публикации квитанцией void (карточка остаётся, робот её пропустит)."""
    rp = os.path.join(xp.drop_dir(), "_receipts", pid + ".json")
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as fh:
            return {"ok": False, "status": "has_receipt", "receipt": json.load(fh).get("status")}
    xp.atomic_write(rp, {"id": pid, "status": "void", "reason": reason, "node": xp.NODE,
                         "ts": int(time.time())})
    return {"ok": True, "status": "void", "id": pid}


def publish_health(rec, waiting, now=None, stale_h=24):
    """Живость публикации судим по возрасту последней квитанции posted, а не любой квитанции.

    14.11 (x-outbox-backlog-407): void пишут сессии на хабе, робот молчал с 08.11 (X 402 credits
    depleted), а бриф назвал его живым по свежей void. Очередь есть + posted старше stale_h = 🔴."""
    now = now or time.time()
    posted = [r.get("ts", 0) for r in rec.values() if r.get("status") == "posted"]
    if not posted:
        return "%s публикаций ещё не было, ждут %d" % ("🔴" if waiting else "·", waiting)
    age = (now - max(posted)) / 3600
    if waiting and age > stale_h:
        return ("🔴 робот не публикует %.0f ч (последний posted), ждут %d: смотри ALERT x-publisher в шине "
                "(402 credits depleted = деньги Антона) и x_publisher.py status на robot-node" % (age, waiting))
    return "· последний posted %.1f ч назад, ждут %d" % (age, waiting)


def status():
    ddir = xp.drop_dir()
    cards = [n for n in os.listdir(ddir) if n.endswith(".json")] if os.path.isdir(ddir) else []
    rec = receipts()
    by = {}
    for r in rec.values():
        by[r.get("status")] = by.get(r.get("status"), 0) + 1
    print("склад X: %d карточек в %s · квитанции %s · без квитанции %d"
          % (len(cards), ddir, by or "нет", len([c for c in cards if c[:-5] not in rec])))
    print("  " + publish_health(rec, len([c for c in cards if c[:-5] not in rec])))
    # воронка одной двери (anton 17.11, Z98927): сколько файлов в каждой папке, двигает только робот
    funnel = [("1-входящие", ddir)] + [(f, os.path.join(ddir, f)) for f in
                                        (getattr(xp, "APPROVED", "2-approved"), getattr(xp, "SENT", "3-sent"),
                                         getattr(xp, "REJECTED", "4-rejected"))]
    print("  воронка: " + " → ".join("%s %d" % (n, len([x for x in os.listdir(p) if x.endswith(".json")])
                                                    if os.path.isdir(p) else 0) for n, p in funnel)
          + ("  · MANUAL: ждём руки Антона" if os.path.exists(os.path.join(ddir, "MANUAL")) else ""))
    for r in sorted(rec.values(), key=lambda r: -r.get("ts", 0))[:8]:
        print("  %s %-8s %s" % (r.get("id"), r.get("status"), r.get("url") or r.get("reason", "")[:90]))
    bare = []
    for n in cards:  # 12.11 P12717: очередь дорисовки видна, иначе мёртвый backfill копит её молча
        if n[:-5] in rec or os.path.isfile(os.path.join(ddir, "_media", n[:-5] + ".png")):
            continue
        try:
            with open(os.path.join(ddir, n), encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, ValueError):
            continue
        if not c.get("image") and not c.get("no_image") and c.get("ts"):
            bare.append(c["ts"])
    if bare:  # сторож вне сторожимого (§5.5): жив ли backfill, судим по возрасту его последней картинки
        mdir = os.path.join(ddir, "_media")
        drawn = [os.path.getmtime(os.path.join(mdir, n)) for n in (os.listdir(mdir) if os.path.isdir(mdir) else [])
                 if n.endswith(".json")]
        idle = (time.time() - max(drawn)) / 3600 if drawn else None
        print("  %s ждут дорисовки картинки: %d, старейшая %.0f ч; последняя дорисовка %s (x_post_image.py "
              "backfill; тишина >24 ч = backfill мёртв)"
              % ("⚠️" if idle is None or idle > 24 else "·", len(bare), (time.time() - min(bare)) / 3600,
                 "не найдена" if idle is None else "%.1f ч назад" % idle))
    fdir = os.path.join(ddir, "_image_failed")
    nf = len([n for n in os.listdir(fdir) if n.endswith(".json")]) if os.path.isdir(fdir) else 0
    if nf:
        print("  ⚠️ ждут картинку: %d в %s (повтор: x_outbox.py retry)" % (nf, fdir))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd")
    e = sub.add_parser("enqueue")
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--text")
    g.add_argument("--file")
    e.add_argument("--session", default="")
    e.add_argument("--closes", default="")
    e.add_argument("--image", help="своя картинка PNG (иначе рисует x_post_image.py)")
    e.add_argument("--style", help="стиль картинки (иначе случайный из 20)")
    e.add_argument("--no-image", dest="no_image", help="причина, почему пост без картинки")
    e.add_argument("--reply", help="ответ под постом только без ссылки (anton 16.11: в X ссылок нет никогда, только link in bio)")
    e.add_argument("--defer-image", dest="defer_image",
                   help="причина: принять без картинки сейчас, дорисует backfill; робот ждёт PNG")
    sub.add_parser("status")
    rt = sub.add_parser("retry")
    rt.add_argument("--limit", type=int, default=1)
    sub.add_parser("reconcile")
    m = sub.add_parser("migrate")
    m.add_argument("--apply", action="store_true")
    m.add_argument("--session", default="")
    v = sub.add_parser("void")
    v.add_argument("--id", required=True)
    v.add_argument("--reason", required=True)
    a = p.parse_args(argv)
    if a.cmd == "void":
        res = void(a.id, a.reason)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ok"] else 2
    if a.cmd == "enqueue":
        text = a.text if a.text is not None else open(a.file, encoding="utf-8").read()
        res = enqueue(text, a.session, a.closes, image=a.image, no_image=a.no_image, style=a.style,
                      reply=a.reply, defer_image=a.defer_image)
        res["reconciled"] = reconcile()
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res["ok"] else (3 if res["status"] == "no_bus" else 2)
    if a.cmd == "retry":
        res = retry(a.limit)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if all(d["status"] in ("queued", "duplicate") for d in res["done"]) else 2
    if a.cmd == "reconcile":
        print("записано квитанций в полосу: %d" % reconcile())
        return 0
    if a.cmd == "migrate":
        res = migrate(a.apply, a.session)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        print("PASS %d -> %s · FAIL %d -> %s" % (
            len(res["pass"]), "на склад" if a.apply else "(dry, без --apply)",
            len(res["fail"]), "пометка gate_hold" if a.apply else "(dry)"))
        return 0
    if a.cmd == "status":
        reconcile()
        return status()
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
