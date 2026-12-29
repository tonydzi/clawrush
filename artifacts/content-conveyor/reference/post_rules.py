#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""post_rules.py - ОДИН сторож публикаций: правила текста для каждой площадки в одном файле.

ПАСПОРТ (§5.8)
  зачем:    anton 17.11.2026 (сессия Z98927): «должен быть один сторож, один гейтвей, через который
            всё идёт; не должно быть сторожей добрее и злее». До этого запрет ссылок в X жил
            копиями в x_publisher, x_post, x_thread_post, typefully_post и retro_x_post, и копии
            расходились: посылка 16.11 обновила скиллы, а скрипты на узлах остались без замка.
  вход:     platform (x, bluesky, mastodon, threads, telegram, facebook; bsky/fb/tg = синонимы), текст, необязательно ответ под постом.
  выход:    список причин отказа ([] = можно). Ничего не пишет, сети не трогает.
  кто зовёт: social_outbox.route/publish (дверь всех площадок кроме X) · x_publisher.route (решает робот, это и есть дверь) · x_outbox.enqueue (ранний
            отказ сессии) · x_post / x_thread_post / typefully_post (отказ до склада).
  правила X: ссылок нет НИГДЕ (тело, ответ, комментарий), призыв = «link in bio», ссылки на
            GitHub лежат в био @Tony_Stef_ (anton 16.11 и 17.11). Пусто = отказ. >280 = отказ.
  что ломается: новая зона домена не в списке -> голый «foo.zone» без пути проскочит; домен с
            путём ловится всегда. Добавляй зону в URL_RE здесь, больше нигде.
  рельса:   нет (0 LLM). Сторож: _test_post_rules.py.
"""
import re
import sys
import unicodedata

# Ссылка в X = $0.20 за пост вместо $0.015 и режет охват (docs.x.com pricing, замер 16.11).
URL_RE = re.compile(r"https?://|www\.|\b[a-z0-9-]+\.[a-z]{2,}/\S"
                    r"|\b[a-z0-9-]+\.(?:com|io|dev|org|net|ai|co|app|me|ly|so|gg|xyz|sh|info|biz|tv|to|gl"
                    r"|ru|pt|de|fr|uk|es|nl|pl|br|in|cn|eu|jp|us|ca|it|ch|se|no|fi|be|kz|ua|il|link|site|page"
                    r"|edu|gov|life|online|cloud|tech|blog|news|live|studio|run|new|fyi|space|store|club|art"
                    r"|world|today|pro|tools|works|wiki|codes|email|team|one|top|host|lol|ninja|ly)\b",
                    re.I)
LINK_PHRASE = "link in bio"
# anton 18.11.2026 (рельса 001, fire v001-e9d29fc4e3): в КАЖДОМ посте X призыв один: «ссылка в био
# или напишите мне в личку, я дам ссылку». «Ссылка в первом комментарии» не пишем никогда: робот её вырезает.
X_CTA_EN = "Link in bio, or DM me and I'll send it."
X_CTA_RU = "Ссылка в био, или напишите мне в личку, пришлю."
X_CTA_SHORT = {"en": "Link in bio or DM me.", "ru": "Ссылка в био или в личке."}
# фраза «ссылка/подробности в первом комментарии» целиком (до конца предложения): её робот вырезает
COMMENT_CTA_RE = re.compile(
    r"[^.!?\n]{0,80}(?:first (?:comment|reply)|(?:link|links|url)s? (?:is |are )?(?:below|in (?:the )?(?:comments?|repl(?:y|ies)|thread))"
    r"|in the comments\b|👇\s*(?:link|ссылк)|в перв\w* (?:коммент\w*|ответ\w*)|ссылк\w* (?:ниже|в коммент\w*|в ответ\w*)"
    r"|[—:-]\s*в коммент\w*)[^.!?\n]{0,40}[.!?]?",
    re.I)
# старые формы призыва про био, их заменяет единый призыв (не дублируем две фразы в одном посте)
OLD_BIO_RE = re.compile(r"\s*(?:[\w ,&]{0,30}:\s*)?(?:link in (?:my )?bio|ссылк\w* в (?:био|профиле))"
                        r"(?:[^.\n!]{0,60})?[.!]?", re.I)
# anton 17.11 (Z98927): «так же для других соцсетей» -> одна таблица на все площадки, больше нигде.
# Ссылки запрещены только там, где они стоят денег или режут охват по замеру; остальные пускают.
LIMITS = {"x": 280, "bluesky": 300, "mastodon": 500, "threads": 500, "telegram": 4096,
          "facebook": 63206}
NO_LINKS = {"x"}
ALIASES = {"bsky": "bluesky", "fb": "facebook", "tg": "telegram", "twitter": "x", "masto": "mastodon"}
PLATFORMS = tuple(LIMITS)


def norm(platform):
    p = (platform or "").strip().lower()
    return ALIASES.get(p, p)


# e-mail не ссылка (retro_x_post 06.11); «a@b.com/путь» = ссылка (панель 17.11, Gemini), его не вычитаем
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w/.-])")


def links(text):
    return [m.group(0) for m in URL_RE.finditer(EMAIL_RE.sub(" ", text or ""))]


def has_link(text):
    return bool(links(text))


def _x_len(text):
    try:  # взвешенный счёт X (emoji/CJK = 2) живёт в retro_x_post; нет модуля = простая длина
        import retro_x_post
        return retro_x_post.x_length(text)
    except Exception:  # noqa: BLE001  запас в сторону отказа (панель 17.11): не-ASCII считаем за 2
        return sum(1 if ord(ch) < 0x1100 else 2 for ch in unicodedata.normalize("NFC", text))


def _len(platform, text):
    """Длина по правилу самой площадки: X взвешенно, Bluesky графемы, Mastodon URL=23."""
    if platform == "x":
        return _x_len(text)
    try:
        if platform == "bluesky":
            import bsky_post
            return bsky_post.graphemes(text)
        if platform == "mastodon":
            import masto_post
            return masto_post.length(text)
    except Exception:  # noqa: BLE001  нет модуля = простая длина, она не меньше настоящей
        pass
    return len(text)


def check(platform, text, reply=None):
    """-> [] если пост можно выпускать, иначе список причин (коротко, для 4-rejected)."""
    platform = norm(platform)
    text = (text or "").strip()
    why = []
    if platform not in LIMITS:
        return ["unknown_platform %r (known: %s)" % (platform, ", ".join(PLATFORMS))]
    if not text:
        why.append("empty")
    if platform in NO_LINKS:
        if has_link(text):
            why.append("url_in_body (%s: no links, only '%s')" % (platform.upper(), LINK_PHRASE))
        if reply and has_link(reply):
            why.append("url_in_reply (%s: no links, only '%s')" % (platform.upper(), LINK_PHRASE))
    n = _len(platform, text) if text else 0
    if n > LIMITS[platform]:
        why.append("too_long %d>%d" % (n, LIMITS[platform]))
    return why


def x_cta(text):
    """Текст поста X -> тот же текст с единым призывом в конце (anton 18.11).
    Зовёт робот x_publisher прямо перед отправкой, id карточки не меняется. Язык по кириллице.
    Старая фраза «link in bio …» и «ссылка в первом комментарии» вырезаются, а не дублируются. Не влезает в 280 = короткая форма,
    не влезает и она = текст как есть (пост не теряем)."""
    text = (text or "").strip()
    if not text or X_CTA_EN.lower() in text.lower() or X_CTA_RU.lower() in text.lower():
        return text
    cyr = sum(1 for ch in text if "а" <= ch.lower() <= "я" or ch.lower() == "ё")
    lat = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    lang = "ru" if cyr > lat else "en"
    body = OLD_BIO_RE.sub("", COMMENT_CTA_RE.sub("", text)).rstrip()  # «в первом комменте» -> вон
    for cta in ((X_CTA_RU if lang == "ru" else X_CTA_EN), X_CTA_SHORT[lang]):
        cand = (body + "\n\n" + cta) if body else cta
        if _x_len(cand) <= LIMITS["x"]:
            return cand
    return text


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "cta":
        print(x_cta(" ".join(sys.argv[2:])))
        sys.exit(0)
    if len(sys.argv) < 3:
        print("usage: post_rules.py <platform> \"<text>\"   # rc 0 можно, rc 4 нельзя")
        sys.exit(2)
    res = check(sys.argv[1], " ".join(sys.argv[2:]))
    print("OK" if not res else "REFUSE: " + "; ".join(res))
    sys.exit(4 if res else 0)
