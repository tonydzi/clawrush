#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""social_outbox.py - ОДНА дверь публикаций во все соцсети, кроме X (у X своя: x_outbox/x_publisher).

ПАСПОРТ (§5.8)
  зачем:    anton 17.11.2026 (Z98927): «одна дверь, один сервис, через который идёт всё; один сторож
            на каждую социалку; папочка на approve, approved, запущен; АК-47», затем «теперь так же
            сделай для других соцсетей». До этого Bluesky и Mastodon постило зеркало напрямую,
            Threads и Facebook постили браузерные рутины, Telegram писали tg_channel_post и MCP,
            Publora постила в три сети: пять дверей, у каждой свой сторож.
  воронка:  $MACHINE_BUS_DIR/social-outbox/<площадка>/   (синкается Syncthing, видно глазами)
              <id>.json        входящие: сюда кладёт enqueue
              2-approved/      сторож пропустил, ждёт выпуска
              3-sent/          опубликовано, в карточке url
              4-rejected/      сторож отказал, в карточке причина
              MANUAL           файл-флаг: Антон одобряет сам, перетаскивая карточку в 2-approved
            Файлы двигает только робот (route/publish) и руки через take/done/fail.
  сторож:   post_rules.check(площадка, текст): один на все площадки. Проверяет при входе (enqueue),
            при сортировке (route) и ещё раз у двери (publish/take): карточку, брошенную прямо
            в 2-approved, сторож всё равно видит.
  выпуск:   робот API (tick/publish): bluesky (bsky_post.publish), mastodon (masto_post.publish),
            telegram (tg_channel_post.py, канал из карточки).
  не здесь: X (x_outbox.py: картинки, OAuth, дневной потолок, робот на robot-node) и
            Threads/Facebook (нет API, постит браузерная рутина из своей очереди
            social_next_pending.py: трекер + банк; сторож там тот же post_rules). Вторую
            очередь для них здесь не держим: два источника правды разъезжаются (АК-47, 18.11).
  реестр:   §3.2, как у двери X: до выпуска `pub_gate.py can-post` (пауза площадки, дневной потолок,
            например @ClawEng ≤1 в сутки), после выпуска `pub_gate.py posted`. Реестр сказал нет или
            не ответил = карточка ждёт в 2-approved, причина в last_error.
  темп:     робот выпускает ≤1 пост на площадку за тик. Стоп-кран: STOP-POSTING.flag в
            ~/.claude/postbox/ или в $MACHINE_BUS_DIR (как у робота X и зеркала).
  обрыв:    перед сетью карточка получает status=sending; сеть упала посреди = status=unknown,
            робот её больше не трогает (лишний пост хуже пропущенного), status показывает «сверь»
            для unknown и sending, оставшегося после остановки процесса.
            Сверил руками: опубликован = перетащи карточку в 3-sent, нет = сотри в ней "status".
  один узел: робот живёт на одной машине; замок .lock страхует от двух запусков на ней.
  кто зовёт: задача «Social Outbox Tick» на laptop-1 (`social_outbox.py tick` раз в 2 ч:
            зеркало X кладёт копии в bluesky/mastodon, робот выпускает) · скиллы публикаций
            (enqueue).
  обход:    bsky_post/masto_post `post` без --dry-run, publora_post и tg_channel_post без
            SOCIAL_ONE_DOOR_RAIL=1 кладут в эту воронку или отказывают (rc 4).
  откат:    задача Social Outbox Tick (до 18.11 звалась Bluesky Mirror) обратно на `bsky_mirror.py run`, файлы *.bak-Z98927-social.
  рельса:   нет (0 LLM). Сторож: _test_social_outbox.py.

USAGE
  social_outbox.py enqueue --platform P [--channel K] [--origin O] [--session S] "text" ["part2" ...]
  social_outbox.py enqueue-article --file CARD.json [--dry-run]  # hook_en, body_en, link
  social_outbox.py route [--platform P]
  social_outbox.py publish [--platform P] [--dry-run]       # робот API, ≤1 пост на площадку
  social_outbox.py tick                                     # зеркало X + route + publish
  social_outbox.py status
"""
import glob
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import post_rules  # noqa: E402

HOME = os.path.expanduser("~")
APPROVED, SENT, REJECTED = "2-approved", "3-sent", "4-rejected"
FOLDERS = ("", APPROVED, SENT, REJECTED)
MANUAL_FLAG = "MANUAL"
RAIL_ENV = "SOCIAL_ONE_DOOR_RAIL"
# площадка -> модуль-отправитель; у каждой робот API, функции в SENDERS
ROBOT = {"bluesky": "bsky_post", "mastodon": "masto_post", "telegram": "tg_channel_post"}
PLATFORMS = tuple(ROBOT)
ELSEWHERE = {"x": "x_outbox.py enqueue",
             "threads": "банк Threads-Posts-Bank.md, очередь social_next_pending.py --platform threads",
             "facebook": "трекер публикаций, очередь social_next_pending.py --platform fb"}
USAGE = os.environ.get("SOCIAL_OUTBOX_USAGE") or os.path.join(HOME, ".claude", "usage", "social_outbox.jsonl")
PUB_GATE = os.environ.get("SOCIAL_OUTBOX_PUB_GATE") or os.path.join(HERE, "pub_gate.py")
RETRY_S = 6 * 3600  # не дошло до сети (пауза, нет ключа, замок) -> следующая попытка не раньше


def _bus():
    v = os.environ.get("MACHINE_BUS_DIR")
    if not v:
        try:
            with open(os.path.join(HOME, ".claude", "machine.env"), encoding="utf-8") as f:
                for ln in f:
                    if ln.startswith("MACHINE_BUS_DIR="):
                        v = ln.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
    return v or os.path.join(HOME, "Obsidian", "Anton-Knowledge", "_machine-bus")


def base():
    return os.environ.get("SOCIAL_OUTBOX_DIR") or os.path.join(_bus(), "social-outbox")


def pdir(platform, folder=""):
    return os.path.join(base(), platform, folder)


def _plat(p):
    p = post_rules.norm(p)
    if p in ELSEWHERE:
        raise SystemExit("%s идёт своей дверью: %s" % (p, ELSEWHERE[p]))
    if p not in PLATFORMS:
        raise SystemExit("unknown platform %r, known: %s" % (p, ", ".join(PLATFORMS)))
    return p


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _usage(event, outcome, note=""):
    try:
        os.makedirs(os.path.dirname(USAGE), exist_ok=True)
        with open(USAGE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": int(time.time()), "node": socket.gethostname(),
                                "actor": os.environ.get("CLAUDE_CODE_SESSION_ID", "cli"),
                                "event": event, "outcome": outcome, "note": note[:200]},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def card_id(platform, texts, external=None):
    """Keep legacy card IDs and include the article link for Bluesky previews.

    updated: 2026-12-09
    """
    material = platform + "\n" + "\n\x1e".join(texts)
    if external:
        material += "\x1f" + external["uri"]
    return hashlib.sha1(material.encode("utf-8")).hexdigest()[:16]


def where(platform, cid):
    for f in FOLDERS:
        p = os.path.join(pdir(platform, f), cid + ".json")
        if os.path.isfile(p):
            return f or "root", p
    return None, None


def _article_url(value):
    """Accept an absolute HTTP(S) article URL without credentials or whitespace.

    updated: 2026-12-09
    """
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    try:
        url = urlsplit(value)
        return bool(url.scheme in ("https", "http") and url.hostname and url.username is None)
    except ValueError:
        return False


def judge(card):
    """Сторож: все части поста по правилам площадки. [] = можно."""
    texts = card.get("texts")
    if not isinstance(texts, list) or not texts or not all(isinstance(t, str) for t in texts):
        return ["no_texts"]
    why = []
    if "bsky_external" in card:
        external = card["bsky_external"]
        if (card.get("platform") != "bluesky" or not isinstance(external, dict)
                or set(external) != {"uri", "title", "description"}
                or not _article_url(external["uri"])
                or not isinstance(external["title"], str) or external["title"] != texts[0]
                or not isinstance(external["description"], str) or len(external["description"]) > 240):
            why.append("invalid Bluesky article preview")
    if card.get("platform") == "telegram":  # робот шлёт части одним сообщением: судим склейку
        texts = ["\n\n".join(texts)]
    for i, t in enumerate(texts):
        why += [("part%d: " % (i + 1) if len(texts) > 1 else "") + w
                for w in post_rules.check(card.get("platform", ""), t)]
    if card.get("platform") == "telegram":
        ch = card.get("channel")
        try:
            import tg_channel_post
            known = set(tg_channel_post.CHANNELS)
        except Exception:  # noqa: BLE001  модуль не грузится = канал проверит сам tg_channel_post
            known = None
        if not ch:
            why.append("telegram: no channel (enqueue --channel <key из tg_channel_post.py --list>)")
        elif known is not None and ch not in known:
            why.append("telegram: channel %r not in whitelist" % ch)
    return why


def enqueue(platform, texts, origin="", session="", **extra):
    """-> (rc, msg). rc 0 = в воронке, 4 = сторож отказал сразу, 1 = уже есть."""
    platform = _plat(platform)
    texts = [t.strip() for t in texts if t and t.strip()]
    card = dict(extra, platform=platform, texts=texts, ts=time.time(),
                origin=origin or socket.gethostname(),
                session=session or os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    why = judge(card)
    if why:
        _usage("enqueue", "refused", "; ".join(why))
        return 4, "REFUSE: " + "; ".join(why)
    cid = card_id(platform, texts, card.get("bsky_external"))
    card["id"] = cid
    got, _ = where(platform, cid)
    if got:
        return 1, "DUPLICATE %s already in %s/%s" % (cid, platform, got)
    _write(os.path.join(pdir(platform), cid + ".json"), card)
    _usage("enqueue", "ok", "%s/%s" % (platform, cid))
    return 0, "QUEUED %s/%s" % (platform, cid)


def _article_cards(article):
    """Render a prepared English article to the two existing queue card shapes.

    Take the first paragraph, shortening at sentence boundaries when needed.
    Leave the source untouched and fetch nothing from the article URL.
    updated: 2026-12-09
    """
    import masto_post

    values = [article.get(key) for key in ("hook_en", "body_en", "link")]
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise ValueError("article requires nonempty hook_en, body_en and link")
    hook, body, link = (value.strip() for value in values)
    if not _article_url(link):
        raise ValueError("link must be an absolute HTTP(S) article URL")
    first = re.split(r"\n[^\S\n]*\n", body, maxsplit=1)[0]
    paragraph = " ".join(first.split())
    ends = [m.end() for m in re.finditer(r"""[.!?]["”')]*(?=\s|$)""", paragraph)]
    # Prefer the full paragraph if it fits. Otherwise use the longest complete prefix.
    prefixes = [paragraph] + [paragraph[:end] for end in reversed(ends)]
    description = next((text for text in prefixes if len(text) <= 240), "")
    mastodon_prefix = next(
        (text for text in prefixes
         if masto_post.length("\n\n".join(filter(None, (hook, text, link)))) <= masto_post.MAX_LEN),
        "",
    )
    if not mastodon_prefix:
        raise ValueError("Mastodon: no full sentence from the first paragraph fits")
    return [
        {"platform": "bluesky", "texts": [hook],
         "bsky_external": {"uri": link, "title": hook, "description": description}},
        {"platform": "mastodon", "texts": ["\n\n".join(filter(None, (hook, mastodon_prefix, link)))]},
    ]


def _enqueue_article(argv):
    """Validate both renderings before queueing them, or display a read-only preview.

    Re-running after a partial write uses the existing per-platform duplicate check.
    updated: 2026-12-09
    """
    path = _opt(argv, "--file")
    if not path or argv not in ([], ["--dry-run"]):
        print("usage: enqueue-article --file CARD.json [--dry-run]", file=sys.stderr)
        return 2
    article = _read(path)
    try:
        if article is None:
            raise ValueError("article file must contain a readable JSON object")
        cards = _article_cards(article)
        for card in cards:
            why = judge(card)
            if why:
                raise ValueError("%s: %s" % (card["platform"], "; ".join(why)))
    except ValueError as exc:
        print("REFUSE: %s" % exc, file=sys.stderr)
        return 4
    if argv:
        print(json.dumps(cards, ensure_ascii=False))
        return 0
    for card in cards:
        rc, msg = enqueue(**card, origin="enqueue-article")
        print(msg)
        if rc not in (0, 1):
            return rc
    return 0


def _move(src, platform, folder, card, **extra):
    card = dict(card, **extra)
    card.update(moved_to=folder, moved_by=socket.gethostname(), moved_ts=int(time.time()))
    _write(os.path.join(pdir(platform, folder), os.path.basename(src)), card)
    os.remove(src)
    return card


def _cards(platform, folder=""):
    out = []
    for p in sorted(glob.glob(os.path.join(pdir(platform, folder), "*.json"))):
        stem = os.path.basename(p)[:-5]
        if "sync-conflict" in stem or not stem.replace("-", "").replace("_", "").isalnum():
            continue  # копия Syncthing не карточка: её не выпускаем (панель 17.11, Grok)
        c = _read(p)
        if c is not None:
            c["id"] = stem  # id = имя файла, а не поле внутри (панель 17.11, Gemini)
            out.append((c.get("ts") or 0, p, c))
    return [(p, c) for _, p, c in sorted(out, key=lambda x: x[0])]


def route(platforms=None):
    """Входящие -> 2-approved | 4-rejected. MANUAL = ждут Антона во входящих."""
    moved = {APPROVED: 0, REJECTED: 0, "held": 0}
    for plat in platforms or PLATFORMS:
        manual = os.path.exists(os.path.join(pdir(plat), MANUAL_FLAG))
        for path, card in _cards(plat):
            card["platform"] = plat
            why = judge(card)
            if why:
                _move(path, plat, REJECTED, card, rejected="; ".join(why))
                moved[REJECTED] += 1
            elif manual:
                moved["held"] += 1
            else:
                _move(path, plat, APPROVED, card)
                moved[APPROVED] += 1
    return moved


LOCK_STALE_S = 1800


def _lock(platform):
    """Один выпускающий на площадку: замок-файл O_EXCL (панель 17.11: двойной пост при двух тиках)."""
    p = os.path.join(pdir(platform), ".lock")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    try:
        if time.time() - os.path.getmtime(p) > LOCK_STALE_S:
            os.remove(p)  # замок умершего процесса
    except OSError:
        pass
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None
    os.write(fd, ("%s %d" % (socket.gethostname(), os.getpid())).encode())
    os.close(fd)
    return p


def _unlock(p):
    try:
        os.remove(p)
    except OSError:
        pass


def stopped():
    return any(os.path.exists(os.path.join(d, "STOP-POSTING.flag"))
               for d in (os.path.join(HOME, ".claude", "postbox"), _bus()))


def _next(plat, dry=False):
    """Вернуть годную карточку из 2-approved или (None, None).

    Пробный запуск пропускает негодные карточки без записи. При выпуске
    они попадают в 4-rejected с причиной.
    updated: 2026-12-09
    """
    for path, card in _cards(plat, APPROVED):
        if card.get("status") in ("sending", "unknown"):
            continue
        if (card.get("retry_after") or 0) > time.time():  # пауза канала/нет ключа не держит очередь
            continue
        card["platform"] = plat
        if os.path.isfile(os.path.join(pdir(plat, SENT), card["id"] + ".json")):
            # Предпросмотр применяет те же условия отбора без перемещения файлов.
            if not dry:
                _move(path, plat, REJECTED, card, rejected="duplicate: already in 3-sent")
            continue
        why = judge(card)
        if why:
            if not dry:
                _move(path, plat, REJECTED, card, rejected="at door: " + "; ".join(why))
            continue
        return path, card
    return None, None


class RetryBeforeSend(Exception):
    """Retry later only when the adapter knows no post was attempted.

    Response parsing and transport errors must go to manual reconciliation.
    updated: 2026-12-09
    """


def _send_bluesky(card):
    import bsky_post
    creds = (bsky_post._creds() or [None])[0]
    if not creds:
        raise RetryBeforeSend("no bsky.env")
    if "bsky_external" in card:
        return bsky_post.publish(card["texts"], creds, external=card["bsky_external"])[0]["url"]
    return bsky_post.publish(card["texts"], creds)[0]["url"]


def _send_mastodon(card):
    import masto_post
    creds = (masto_post._creds() or [None])[0]
    if not creds:
        raise RetryBeforeSend("no mastodon.env")
    return masto_post.publish(card["texts"], creds)[0]["url"]


def _send_telegram(card):
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("\n\n".join(card["texts"]))
        tmp = f.name
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "tg_channel_post.py"),
                            "--channel", card["channel"], "--file", tmp],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, **{RAIL_ENV: "1"}), timeout=180)
    finally:
        os.remove(tmp)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode == 0:
        return out.split("отправлено:", 1)[-1].strip().split()[0] if "отправлено:" in out else ""
    if r.returncode in (1, 2, 3, 4):  # отказ до отправки (канал, пауза, нет сессии, замок): повторим
        raise RetryBeforeSend(out.strip()[-200:])
    raise RuntimeError(out.strip()[-200:])  # rc 5 = упало на отправке: ушло или нет, неизвестно


def registry(args):
    """Общий реестр публикаций (pub_gate.py) -> (rc, последняя строка). Нет двери или зависла = 4."""
    if not os.path.isfile(PUB_GATE):
        return 4, "нет %s" % PUB_GATE
    try:
        r = subprocess.run([sys.executable, PUB_GATE] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=420,
                           env=dict(os.environ, PUB_GATE_ACTOR="social_outbox"))
    except (OSError, subprocess.TimeoutExpired) as e:
        return 4, type(e).__name__
    out = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
    return r.returncode, out[-1] if out else "rc %d" % r.returncode


def reg_key(card):
    """Ключ площадки в registry/limits.json: bluesky, mastodon, tg_<канал>."""
    return "tg_" + card.get("channel", "") if card["platform"] == "telegram" else card["platform"]


SENDERS = {"bluesky": _send_bluesky, "mastodon": _send_mastodon, "telegram": _send_telegram}


def publish(platforms=None, dry=False, senders=None):
    senders = senders or SENDERS
    res = {}
    for plat in platforms or PLATFORMS:
        if stopped():
            res[plat] = "held: STOP-POSTING.flag"
            continue
        lk = None if dry else _lock(plat)
        if not dry and not lk:
            res[plat] = "busy: another publisher holds the lock"
            continue
        try:
            res[plat] = _publish_one(plat, dry, senders)
        finally:
            if lk:
                _unlock(lk)
    return res


HOL_MAX = 30  # сколько удержанных реестром карточек тик пропускает, прежде чем сдаться


def _publish_one(plat, dry, senders):
    """Выпустить ≤1 карточку площадки.

    Карточка, которую реестр держит (пауза канала, потолок), получает retry_after,
    и тик СРАЗУ берёт следующую. До 05.12.2026 тик на этом заканчивался: шесть
    тизеров @ClawRus под стопом Антона по очереди занимали голову и держали всю
    очередь Telegram с 02.12 (19 карточек). Сеть трогаем максимум один раз за тик.
    updated: 2026-12-09
    """
    held, blocked = [], {}  # blocked: ключ канала -> ответ реестра; каждый ключ спрашиваем раз за тик
    for _ in range(HOL_MAX):
        path, card = _next(plat, dry=dry)
        if not card:
            return "idle" if not held else "held by registry: %s" % held[0][:120]
        if dry:
            return "dry %s" % card["id"]
        key = reg_key(card)
        if key in blocked:
            rc, line = 1, blocked[key]
        else:
            rc, line = registry(["can-post", "--platform", key])
        if rc == 0:
            break
        # держим карточку, она не теряется (retry_after)
        _write(path, dict(card, last_error="registry: " + line[:200], retry_after=int(time.time()) + RETRY_S))
        _usage("publish", "held", "%s %s" % (key, line))
        held.append(line)
        if not line.startswith("BLOCKED"):
            # реестр слеп или ответил непонятно: дальше не идём, иначе одна авария
            # поставила бы на паузу всю очередь (панель codex+grok 05.12)
            return "held by registry: %s" % line[:120]
        blocked[key] = line  # пауза или потолок ЭТОГО канала: другие каналы идут дальше
    else:
        return "held by registry: %s" % held[0][:120]
    _write(path, dict(card, status="sending", sending_ts=int(time.time())))
    try:
        url = senders[plat](card)
        # Для этих API URL нужен для сверки. Пустой ответ может прийти уже после публикации.
        if plat in ("bluesky", "mastodon") and (not isinstance(url, str) or not url.strip()):
            raise ValueError("publication response has no URL")
    except RetryBeforeSend as e:  # подтверждённый отказ до попытки публикации
        _write(path, dict(card, last_error=str(e)[:300], retry_after=int(time.time()) + RETRY_S))
        _usage("publish", "retry", "%s %s" % (plat, e))
        return "retry: %s" % str(e)[:120]
    except Exception as e:  # noqa: BLE001  обрыв посреди: повтора нет, сверка
        _write(path, dict(card, status="unknown", last_error=str(e)[:300]))
        _usage("publish", "unknown", "%s %s" % (plat, e))
        return "unknown: %s" % str(e)[:120]
    rc, _ = registry(["posted", "--id", "so-" + card["id"], "--platform", key, "--url", url or "",
                      "--title", " ".join(card["texts"][0].split())[:60]])
    # pub_gate rc 5: запись сохранена локально и ещё ждёт доставки в реестр.
    ledger = {0: "ok", 5: "pending"}.get(rc, "rc %d" % rc)
    _move(path, plat, SENT, dict(card, status="posted"), url=url, ledger=ledger)
    _usage("publish", "ok", "%s %s" % (plat, url))
    return "posted %s" % url


def mirror_x():
    """Зеркало X кладёт копии опубликованных твитов в bluesky/mastodon этой воронки."""
    try:
        import bsky_mirror
    except Exception as e:  # noqa: BLE001
        return {"mirror": "broken: %s" % e}
    return {p: bsky_mirror.run(platform=p) for p in bsky_mirror.PLATFORMS}


def status():
    """Count queue items and deliveries that may need reconciliation without writing.

    updated: 2026-12-09
    """
    out = {"stopped": stopped(), "dir": base()}
    for plat in PLATFORMS:
        row = {f or "root": len(glob.glob(os.path.join(pdir(plat, f), "*.json"))) for f in FOLDERS}
        row["check"] = sum(1 for _, c in _cards(plat, APPROVED) if c.get("status") in ("sending", "unknown"))
        row["manual"] = os.path.exists(os.path.join(pdir(plat), MANUAL_FLAG))
        out[plat] = row
    return out


def _opt(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        try:
            v = argv[i + 1]
        except IndexError:
            raise SystemExit("%s needs a value" % name)
        del argv[i:i + 2]
        return v
    return default


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    cmd, argv = argv[0], list(argv[1:])
    # Не превращаем ошибочно набранный предпросмотр в запуск выпуска или сортировки.
    if cmd in ("tick", "route") and "--dry-run" in argv:
        print("Для предпросмотра используйте publish --dry-run.", file=sys.stderr)
        return 2
    if cmd == "enqueue-article":
        return _enqueue_article(argv)
    plat = _opt(argv, "--platform")
    if cmd == "enqueue":
        if not plat:
            raise SystemExit("enqueue needs --platform")
        extra = {}
        ch = _opt(argv, "--channel")
        if ch:
            extra["channel"] = ch.lower().lstrip("@")
        origin, session = _opt(argv, "--origin", ""), _opt(argv, "--session", "")
        rc, msg = enqueue(plat, [a for a in argv if a != "--"], origin=origin, session=session, **extra)
        print(msg)
        return rc
    if cmd == "route":
        print(json.dumps(route([_plat(plat)] if plat else None), ensure_ascii=False))
        return 0
    if cmd == "publish":
        print(json.dumps(publish([_plat(plat)] if plat else None, dry="--dry-run" in argv),
                         ensure_ascii=False))
        return 0
    if cmd == "tick":
        out = {"mirror": mirror_x(), "routed": route(), "published": publish()}
        print(json.dumps(out, ensure_ascii=False, default=str))
        return 0
    if cmd == "status":
        st = status()
        print("воронка соцсетей: %s%s" % (st["dir"], "  ⛔ STOP-POSTING" if st["stopped"] else ""))
        for plat in PLATFORMS:
            r = st[plat]
            print("  %-9s входящие=%d  2-approved=%d  3-sent=%d  4-rejected=%d%s%s" % (
                plat, r["root"], r[APPROVED], r[SENT], r[REJECTED],
                "  сверить=%d" % r["check"] if r["check"] else "",
                "  MANUAL" if r["manual"] else ""))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
