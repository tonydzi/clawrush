"""Канарейка Neo4j/Relate на Студии: граф [[ссылок]] куска волта и 4 полезных запроса.

Machine: MacStudioM4 · Agent: Claude Code (Opus 5.5) · S92199 · 2026-12-08
Задача Антона (voice001 corr xcbf1aeaa36b551): «хотя бы канарейкой затестить» Neo4j.

Что делает:
  1. Читает (только чтение) .md из выбранных папок волта, вытаскивает inline [[wikilinks]].
  2. Пишет граф (:Note {id, dir})-[:LINKS]->(:Note) во встраиваемую БД Relate
     (Apache-2.0, язык Cypher как у Neo4j, без Docker и облака) во временную папку.
  3. Гоняет 4 запроса, которые нам реально нужны: сироты (правило «>=1 входящая»),
     битые ссылки, хабы по входящим, путь «как связаны A и B»; меряет время и p50/p95.
  4. Печатает JSON-итог в stdout и пишет его в ./result.json.
Чего НЕ делает: не пишет в волт, не шлёт ничего наружу, не трогает brain_ask/sqlite-graph-memory.
Вход: аргументы = папки внутри волта (по умолчанию 03-Insights 06-Concepts 02-Decisions 04-Projects).
"""
import json
import tempfile
import math
import os
import re
import resource
import statistics
import sys
import time

import relate
from markdown_it import MarkdownIt

VAULT = os.path.expanduser("~/Obsidian/Anton-Knowledge")
DIRS = ["03-Insights", "06-Concepts", "02-Decisions", "04-Projects"]  # по умолчанию; main() берёт sys.argv
OUT_DIR = os.path.dirname(os.path.abspath(__file__))  # сюда пишется result.json
# [[Target]] / [[Target|alias]] / [[Target#heading]] / [[Target^block]] -> Target (имя без .md, как резолвит Obsidian)
# Блоки и строки кода убирает готовый разборщик CommonMark (markdown-it-py), а не самодельная регулярка:
# 16 раундов панели 08.12 находили в регулярке всё новые дыры (длина и символ ограды, двойные бэктики).
_MD = MarkdownIt("commonmark")


# Инлайн-код по CommonMark: строка из N бэктиков закрывается ровно N бэктиками.
# Применяется только внутри одного текстового блока (см. visible_text), поэтому пустых строк внутри не бывает.
# Бэктик после НЕЧЁТНОГО числа обратных косых (\`) экранирован и код не открывает; чётное число (\\`)
# гасит само себя (панель Codex r20 и ретро 08.12). Группа 1 = косые перед кодом, их оставляем как есть.
INLINE_CODE_RE = re.compile(r"(?<![`\\])((?:\\\\)*)(`+)(?!`)(.+?)(?<!`)\2(?!`)", re.S)


def visible_text(text):
    """Исходный текст заметки, где строки блоков кода и инлайн-код заменены пробелами.

    updated: 2026-12-08. Вход: сырой Markdown. Выход: та же длина строк, без кода.
    Разборщик CommonMark (markdown-it-py) только находит СТРОКИ блоков (fence ``` ~~~, отступ 4, html_block)
    по tok.map; сам текст НЕ пересобирается из токенов, иначе _курсив_ и *звёздочки* портят имена
    ([[_a]] -> a, [[d*e*f]] -> def: панель Claude r18). HTML-блоки выбрасываются: допущение, что
    Obsidian их не индексирует, НЕ замерено. YAML-шапка остаётся текстом, ссылки там считаются.
    """
    lines = text.split("\n")
    inline_ranges = []
    for tok in _MD.parse(text):
        if tok.type in ("fence", "code_block", "html_block") and tok.map:
            for i in range(tok.map[0], min(tok.map[1], len(lines))):
                lines[i] = ""  # строка блока кода: ссылок в ней для Obsidian нет
        elif tok.type == "inline" and tok.map:
            inline_ranges.append(tok.map)
    # Инлайн-код ищем только внутри одного текстового блока (абзац, заголовок, пункт списка):
    # через границу блоков код не тянется (панель Codex r19: два заголовка подряд).
    for start, end in inline_ranges:
        block = "\n".join(lines[start:end])
        cleaned = INLINE_CODE_RE.sub(lambda m: m.group(1) + re.sub(r"[^\n]", " ", m.group(0)[len(m.group(1)):]), block)
        lines[start:end] = cleaned.split("\n")  # замена сохраняет переносы, число строк не меняется
    return "\n".join(lines)
LINK_RE = re.compile(r"\[\[([^\]|#^\n]+)(?:[#|^][^\]\n]*)?\]\]")  # [[B^блок]] -> B (Grok r13)

# «Как связаны A и B»: кратчайший путь до 6 шагов, битые и внешние цели не считаем мостом.
# Relate (как Neo4j) применяет WHERE внутри поиска: находит кратчайший ЧИСТЫЙ путь (замер 08.12).
PATH_QUERY = ("MATCH p = shortestPath((a:Note {id:$a})-[:LINKS*..6]-(b:Note {id:$b})) "
              "WHERE all(n IN nodes(p) WHERE NOT n.ext) "
              "RETURN [n IN nodes(p) | n.id] AS path")


def note_id(name, lower=True):
    """Нормализует имя или путь заметки: без пробелов по краям, без .md, '/' как разделитель, нижний регистр (lower=True).

    updated: 2026-12-08. Вход: путь файла относительно волта или цель [[ссылки]]. Выход: строка-ключ.
    Папку НЕ отбрасывает: ключ узла = путь в волте, чтобы одноимённые заметки не склеивались
    (дефект, доказанный панелью Codex 08.12). lower=False для ключа узла: x/A.md и x/a.md
    на диске с учётом регистра остаются двумя узлами (панель Codex, раунд 3).
    """
    # [[B\\|alias]] в таблицах Obsidian: снимаем хвостовую обратную косую до замены разделителей (панель Claude r12).
    b = name.strip().rstrip("\\").replace("\\", "/").lstrip("/")
    b = b[:-3] if b.endswith(".md") else b
    return b.lower() if lower else b


def resolve(target, by_lower, by_base, exact=None):
    """Находит ключ заметки по цели [[ссылки]] так, как это делает Obsidian.

    updated: 2026-12-08. Порядок: точный путь -> путь, оканчивающийся на '/цель' ->
    короткое имя (единственное совпадение, а при нескольких кратчайший путь, затем по алфавиту).
    Вход: exact = ключи заметок (точное совпадение с регистром, необязательно), by_lower = {путь в нижнем регистре: [ключи узлов]}, by_base = {короткое имя в нижнем регистре: [ключи]}.
    Выход: (ключ или None если цели нет в срезе, флаг неоднозначности). Сравнение без учёта регистра, как в Obsidian.
    """
    # Точный путь с учётом регистра первым: x/A и x/a на диске с регистром не путаем (панель Codex r4).
    raw = note_id(target, lower=False)
    if exact is not None and raw in exact:
        return raw, False
    t = note_id(target)
    if t in by_lower:
        # Несколько файлов, отличающихся только регистром: берём первый по алфавиту и считаем неоднозначность.
        hits = by_lower[t]
        return min(hits), len(hits) > 1
    cands = by_base.get(t.rsplit("/", 1)[-1], [])
    if "/" in t:
        cands = [c for c in cands if c.lower().endswith("/" + t)]
    if not cands:
        return None, False
    best = min(cands, key=lambda c: (c.count("/"), c))
    return best, len(cands) > 1


def scan(vault=None, dirs=None):
    """Обходит папки волта, возвращает (notes: {key: dir}, edges: [(src, dst)], ambiguous: int). Только чтение.

    updated: 2026-12-08. Два прохода: сперва все заметки среза (ключ = путь от корня волта),
    потом разбор [[ссылок]] через resolve(). Цель вне среза или битая получает ключ
    'external:<имя>'. Самоссылки отбрасываются; дубли рёбер НЕ убираются (это делает вызывающий).
    """
    vault = os.path.realpath(str(vault or VAULT))
    dirs = dirs or DIRS
    # Проход 1: список заметок среза, ключ = путь от корня волта.
    files, seen_full = [], set()
    for d in dirs:
        # Опечатка в имени папки не должна молча давать ноль заметок (панель Codex r17).
        if not os.path.isdir(os.path.join(vault, d)):
            raise FileNotFoundError(f"папки среза нет в волте: {d!r}")
        for root, _dirs, names in os.walk(os.path.join(vault, d)):
            for f in names:
                if f.endswith(".md"):
                    full = os.path.realpath(os.path.join(root, f))
                    if full in seen_full:  # пересекающиеся папки среза не дают дублей (панель Claude r7)
                        continue
                    seen_full.add(full)
                    files.append((note_id(os.path.relpath(full, vault), lower=False), d, full))
    notes = {k: d for k, d, _ in files}
    by_lower, by_base = {}, {}
    for k in notes:
        by_lower.setdefault(k.lower(), []).append(k)  # x/A и x/a: храним оба (панель Codex r7)
        by_base.setdefault(k.rsplit("/", 1)[-1].lower(), []).append(k)
    # Проход 2: каждая [[ссылка]] резолвится в ключ заметки или во внешний узел.
    edges, ambiguous = [], 0
    for src, _d, full in files:
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for m in LINK_RE.finditer(visible_text(text)):
            dst, amb = resolve(m.group(1), by_lower, by_base, exact=notes)
            ambiguous += amb
            if dst is None:
                dst = "external:" + note_id(m.group(1))
            if dst != src:
                edges.append((src, dst))
    return notes, edges, ambiguous


def timed(db, q, params=None, n=1):
    """Выполняет запрос n раз; возвращает (последний результат, список миллисекунд). updated: 2026-12-08."""
    ms, res = [], None
    for _ in range(n):
        t = time.perf_counter()
        res = db.execute(q, params or {})
        ms.append((time.perf_counter() - t) * 1000)
    return res, ms


def load_graph(db, notes, edges):
    """Пишет узлы (:Note {id, dir, ext}) и рёбра [:LINKS] в открытую БД Relate.

    updated: 2026-12-08. Цели ссылок вне среза (или битые) получают ext=true и dir=null,
    чтобы сироты считались только среди своих заметок. Признак отдельный от dir: папка
    с именем 'external' больше не путается с внешней целью (панель Codex r6). Пачки по 5000 через UNWIND.
    """
    # Свои заметки: ext=false и их папка; цели вне среза: ext=true.
    rows = [{"id": k, "dir": v, "ext": False} for k, v in notes.items()]
    seen = set(notes)
    for _, dst in edges:
        if dst not in seen:
            seen.add(dst)
            rows.append({"id": dst, "dir": None, "ext": True})
    db.execute("CREATE INDEX note_id IF NOT EXISTS FOR (n:Note) ON (n.id)")
    for i in range(0, len(rows), 5000):
        db.execute("UNWIND $rows AS r CREATE (:Note {id: r.id, dir: r.dir, ext: r.ext})", {"rows": rows[i:i + 5000]})
    er = [{"s": s, "d": d} for s, d in edges]
    for i in range(0, len(er), 5000):
        db.execute("UNWIND $rows AS r MATCH (a:Note {id: r.s}), (b:Note {id: r.d}) CREATE (a)-[:LINKS]->(b)",
                   {"rows": er[i:i + 5000]})


def orphan_count(db):
    """Сколько заметок среза без единой входящей [[ссылки]] (наше правило «>=1 входящая»)."""
    r = db.execute("MATCH (n:Note) WHERE NOT n.ext AND NOT ()-[:LINKS]->(n) RETURN count(n) AS c")
    return r.data[0]["c"]


def main(argv=None, vault=None, out_dir=None):
    """Сканирует волт, строит граф Relate во временной папке, гоняет 4 замера, пишет out_dir/result.json, печатает и возвращает итог.

    updated: 2026-12-08. argv = папки среза (None -> sys.argv[1:], пусто -> DIRS); vault и out_dir
    подменяются в тестах. Не пишет в волт и ничего не удаляет сам: граф живёт в TemporaryDirectory,
    её убирает стандартная библиотека (панель Codex r5: прежний rmtree мог стереть чужую папку 'store').
    """
    dirs = (sys.argv[1:] if argv is None else argv) or DIRS
    out_dir = str(out_dir or OUT_DIR)
    with tempfile.TemporaryDirectory(prefix="relate-canary-") as tmp:
        return _run(dirs, vault, out_dir, os.path.join(tmp, "store"))


def _run(dirs, vault, out_dir, store):
    """Тело main(): store = путь строкой внутри временной папки (relate.Database не принимает Path)."""
    t0 = time.perf_counter()
    notes, edges, ambiguous = scan(vault=vault, dirs=dirs)
    edges = list(set(edges))
    t_scan = time.perf_counter() - t0

    db = relate.Database(store)
    try:  # БД закрывается и при ошибке запроса (панель Claude r7)
        t1 = time.perf_counter()
        load_graph(db, notes, edges)
        db.flush()
        t_load = time.perf_counter() - t1

        out = {"dirs": dirs, "files": len(notes), "ambiguous_links": ambiguous, "nodes": db.node_count(), "links": db.relationship_count(),
               "scan_s": round(t_scan, 2), "load_s": round(t_load, 2),
               "rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576, 1)}

        t = time.perf_counter()
        out["orphans"] = orphan_count(db)
        out["orphans_ms"] = round((time.perf_counter() - t) * 1000, 1)
        r, ms = timed(db, "MATCH (n:Note {ext:true}) RETURN count(n) AS c")
        out["targets_outside_slice"] = r.data[0]["c"]
        r, ms = timed(db, "MATCH (n:Note)<-[:LINKS]-() WHERE NOT n.ext "
                          "RETURN n.id AS id, count(*) AS inbound ORDER BY inbound DESC LIMIT 5")
        out["top_hubs"] = r.data
        out["hubs_ms"] = round(ms[0], 1)
        # 2-шаговый запрос «соседи соседей» от самого крупного хаба: замер p50/p95 на 20 повторах
        hub = out["top_hubs"][0]["id"] if out["top_hubs"] else None
        if hub:
            r, ms = timed(db, "MATCH (a:Note {id:$id})-[:LINKS]-()-[:LINKS]-(c:Note) WHERE c <> a "
                              "RETURN count(DISTINCT c) AS c", {"id": hub}, n=20)
            ms.sort()
            out["two_hop_from_top_hub"] = r.data[0]["c"]
            out["two_hop_p50_ms"] = round(statistics.median(ms), 1)
            out["two_hop_p95_ms"] = round(ms[max(0, math.ceil(len(ms) * 0.95) - 1)], 1)  # p95 по ближайшему рангу
        # «Как связаны A и B»: кратчайший путь между двумя сегодняшними заметками ДР про Neo4j
        a, b = "04-Projects/graph-db-vs-rag-dr-2026-12-08", "06-Concepts/concept-vector-database-memory"
        # Пустой путь не должен выглядеть как «связи нет», если концов просто нет в срезе (панель Codex 08.12).
        missing = [x for x in (a, b) if x not in notes]
        if missing:
            out["path_example"] = {"from": a, "to": b, "error": f"концов нет в срезе: {missing}"}
        else:
            try:
                r, ms = timed(db, PATH_QUERY, {"a": a, "b": b})
                out["path_example"] = {"from": a, "to": b, "result": r.data, "ms": round(ms[0], 1)}
            except Exception as e:  # shortestPath может быть не поддержан: это тоже результат канарейки
                out["path_example"] = {"error": f"{type(e).__name__}: {e}"[:300]}
    finally:
        db.close()
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    main()
