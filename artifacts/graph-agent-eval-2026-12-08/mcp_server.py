"""MCP-сервер графа ссылок волта для агентов (канарейка): только чтение, стандартная библиотека + relate-db.

Machine: MacStudioM4 · Agent: Claude Code (Sonnet 5.5) · Operator: Anton · 2026-12-08 · сессия S81337
Задача: corr_id voice001:-5275713242:xcbf1aeaa36b551, «подключить граф агентам».

Зачем свой рядом со штатным: штатный `bin/relate-darwin-arm64 serve --mcp stdio --read-only` (MCP vault-graph-relate,
поставлен 08.12 после «да» Антона) даёт только read_cypher и get_schema. Этот файл добавляет агенту готовые вопросы
без Cypher: «как связаны A и B» по имени заметки, соседи, сироты. Оба читают один граф store-mcp/ без замка записи.

Режимы:
  python mcp_server.py --build   # ~5 мин: сканирует волт, пишет граф в ~/Library/Application Support/vault-graph/store-mcp
  python mcp_server.py           # MCP по stdio (JSON-RPC, по строке на сообщение), граф только читается

Инструменты: graph_stats, neighbors(note, direction), link_path(a, b), orphans(limit), cypher_read(query).
Чего НЕ делает: не пишет в волт и в граф (cypher_read отвергает всё, кроме чтения), не ищет по смыслу
(для этого живой поиск волта), не обновляет граф сам (волт растёт ~40 заметок в час: --build по расписанию).
"""
import collections
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# Граф на внутреннем диске: launchd не может писать на внешний том Vault (замер 08.12: mkdtemp -> PermissionError).
STORE = os.environ.get("CANARY_MCP_STORE", os.path.expanduser("~/Library/Application Support/vault-graph/store-mcp"))
PROTOCOL = "2024-11-05"
MAX_ROWS = 50

# Слова, после которых запрос уже не «только чтение». Проверяются по тексту без строковых литералов.
WRITE_WORDS = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|CALL|LOAD|FOREACH|INDEX|CONSTRAINT|COPY|IMPORT|EXPORT|ATTACH)\b",
    re.I)
_STR = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`")


def is_read_only(query):
    """True, если запрос выглядит как чтение: одна команда, без слов записи вне строковых литералов.

    Защита от тихой записи агентом; не заменяет права ОС (граф и так производный, волт он не трогает).
    """
    if not isinstance(query, str) or not query.strip():
        return False
    if "//" in query or "/*" in query:
        return False  # комментарий может спрятать SET в ложный литерал (панель agy 08.12)
    bare = _STR.sub("''", query)
    if ";" in bare.strip().rstrip(";"):
        return False
    return WRITE_WORDS.search(bare) is None


class BuildCheckError(RuntimeError):
    """Новый граф не совпал с прочитанным волтом: старый граф оставлен на месте."""


def build(vault=None, dirs=None, store=None):
    """Одна сборка за раз: замок flock на файле store + ".lock" (панель Codex r7: две сборки делили store.old,
    и откат одной падал, потому что вторая уже удалила резерв). Вторая сборка ждёт первую. Только macOS/Linux.

    updated: 2026-12-08. Вход и выход как у _build_locked().
    """
    import fcntl
    path = os.path.abspath(str(store or STORE))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # снимается при закрытии файла, даже если сборка упала
        return _build_locked(vault, dirs, path)


def _build_locked(vault=None, dirs=None, store=None):
    """Сканирует волт и меняет граф store на новый, только если новый прошёл сверку.

    updated: 2026-12-08. Шаги: скан -> запись во временную папку рядом -> close() -> переоткрыть
    только для чтения и сверить число заметок и сами пары связей с прочитанным (замер 08.12: прогон launchd
    дал exit 0, но 68 805 связей вместо 238 108; граф без сверки ушёл бы агентам) -> подмена.
    Подмена: store -> store.old, новый -> store; если второй перенос упал, store.old возвращается.
    Выход: {"notes", "edges", "store"}. Не трогает волт. Ошибка сверки = BuildCheckError, старый граф цел.
    """
    import canary
    import relate
    store = os.path.abspath(str(store or STORE))  # abspath снимает хвостовой слэш: иначе .old лёг бы внутрь store
    os.makedirs(os.path.dirname(store), exist_ok=True)  # первая сборка на чистой машине
    notes, edges, _amb = canary.scan(vault, dirs)
    tmp = tempfile.mkdtemp(prefix="store-mcp-new-", dir=os.path.dirname(store))
    try:
        new = os.path.join(tmp, "g")
        db = relate.Database(new)
        canary.load_graph(db, notes, edges)
        db.close()  # явный checkpoint до переноса, а не надежда на сборщик мусора
        chk = relate.Database(new, read_only=True)
        # Сверяем сами заметки (id, папка), а не их число (панель Codex r9: подмена одной заметки другой
        # сохраняет счёт). Counter ловит и дубли id.
        got_n = collections.Counter((r["i"], r["d"]) for r in
                                    chk.execute("MATCH (n:Note) WHERE NOT n.ext RETURN n.id AS i, n.dir AS d").data)
        want_n = collections.Counter(notes.items())
        # Сверяем сами пары «откуда -> куда», а не только их число (панель Codex r8: перевёрнутая связь
        # B->C вместо C->B даёт тот же счёт). Counter, потому что одна заметка может ссылаться дважды.
        rows = chk.execute("MATCH (a:Note)-[:LINKS]->(b:Note) RETURN a.id AS s, b.id AS d").data
        chk.close()
        got_e = collections.Counter((r["s"], r["d"]) for r in rows)
        want_e = collections.Counter((s, d) for s, d in edges)
        if got_n != want_n or got_e != want_e:
            diff = sum(((got_e - want_e) + (want_e - got_e)).values())
            raise BuildCheckError(f"сверка: заметок {sum(got_n.values())}/{len(notes)}, связей {sum(got_e.values())}/{len(edges)}, "
                                  f"несовпавших пар {diff}; старый граф оставлен")
        old = store + ".old"
        if not os.path.isdir(store) and os.path.isdir(old):
            os.rename(old, store)  # прошлую сборку убили между переносами: вернуть рабочий граф (панель Codex r3)
        shutil.rmtree(old, ignore_errors=True)  # хвост прошлого сбоя не мешает rename
        had_old = os.path.isdir(store)
        if had_old:
            os.rename(store, old)
        try:
            os.rename(new, store)
        except OSError:
            if had_old:
                os.rename(old, store)  # вернуть рабочий граф на место
            raise
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"notes": len(notes), "edges": len(edges), "store": store}


def resolve_note(db, name):
    """Имя заметки или путь -> (id, [другие кандидаты]). Точный id, иначе совпадение конца пути без учёта регистра."""
    name = (name or "").strip().removesuffix(".md").strip("/")
    if not name:
        return None, []
    r = db.execute("MATCH (n:Note) WHERE NOT n.ext AND n.id = $x RETURN n.id AS id", {"x": name})
    if r.data:
        return r.data[0]["id"], []
    low = name.lower()
    r = db.execute("MATCH (n:Note) WHERE NOT n.ext AND (toLower(n.id) = $x OR toLower(n.id) ENDS WITH $y) "
                   "RETURN n.id AS id", {"x": low, "y": "/" + low})
    ids = sorted((row["id"] for row in r.data), key=lambda s: (s.count("/"), s))
    return (ids[0], ids[1:6]) if ids else (None, [])


def tool_graph_stats(db, args):
    """Счётчики графа: свои заметки (ext=false), все связи [:LINKS], заметки без входящих. Аргументов нет. updated: 2026-12-08."""
    n = db.execute("MATCH (n:Note) WHERE NOT n.ext RETURN count(n) AS c").data[0]["c"]
    e = db.execute("MATCH ()-[r:LINKS]->() RETURN count(r) AS c").data[0]["c"]
    o = db.execute("MATCH (n:Note) WHERE NOT n.ext AND NOT ()-[:LINKS]->(n) RETURN count(n) AS c").data[0]["c"]
    return {"notes": n, "links": e, "orphans_no_inbound": o}


def tool_neighbors(db, args):
    """Соседи заметки: links_to (исходящие, только свои заметки) и linked_from (входящие), до MAX_ROWS каждого.

    Вход: note (имя или путь), direction in|out|both. Выход: словарь или {"error"}. updated: 2026-12-08.
    """
    nid, alts = resolve_note(db, args.get("note"))
    if nid is None:
        return {"error": f"заметка не найдена: {args.get('note')!r}"}
    d = args.get("direction", "both")
    if d not in ("in", "out", "both"):
        return {"error": "direction: in | out | both"}
    out = {"note": nid, "other_matches": alts}
    # Внешние цели (битые ссылки и цели вне среза) отсекает WHERE до LIMIT, иначе они вытесняют живых соседей.
    if d in ("out", "both"):
        r = db.execute("MATCH (:Note {id:$i})-[:LINKS]->(m) WHERE NOT m.ext RETURN DISTINCT m.id AS id LIMIT $l",
                       {"i": nid, "l": MAX_ROWS})
        out["links_to"] = [row["id"] for row in r.data]
    if d in ("in", "both"):
        r = db.execute("MATCH (m)-[:LINKS]->(:Note {id:$i}) RETURN DISTINCT m.id AS id LIMIT $l",
                       {"i": nid, "l": MAX_ROWS})
        out["linked_from"] = [row["id"] for row in r.data]
    return out


def tool_link_path(db, args):
    """Кратчайшая цепочка ссылок между a и b (до 6 шагов, без внешних и битых узлов в пути) или path=None. updated: 2026-12-08."""
    a, _ = resolve_note(db, args.get("a"))
    b, _ = resolve_note(db, args.get("b"))
    if a is None or b is None:
        return {"error": "не нашёл заметку: " + ", ".join(repr(x) for x, y in ((args.get("a"), a), (args.get("b"), b)) if y is None)}
    r = db.execute("MATCH p = shortestPath((a:Note {id:$a})-[:LINKS*..6]-(b:Note {id:$b})) "
                   "WHERE all(n IN nodes(p) WHERE NOT n.ext) RETURN [n IN nodes(p) | n.id] AS path",
                   {"a": a, "b": b})
    return {"from": a, "to": b, "path": r.data[0]["path"] if r.data else None,
            "note": None if r.data else "пути до 6 шагов нет (внешние и битые цели мостом не считаются)"}


def tool_orphans(db, args):
    """Список своих заметок без входящих ссылок, по алфавиту; limit зажат в 1..MAX_ROWS. updated: 2026-12-08."""
    try:
        raw = args.get("limit")
        lim = max(1, min(20 if raw is None else int(raw), MAX_ROWS))  # 0 -> 1, а не 20 (панель Codex r10)
    except (TypeError, ValueError):
        lim = 20  # мусор в limit не роняет инструмент

    r = db.execute("MATCH (n:Note) WHERE NOT n.ext AND NOT ()-[:LINKS]->(n) RETURN n.id AS id ORDER BY id LIMIT $l",
                   {"l": lim})
    return {"orphans": [row["id"] for row in r.data]}


def tool_cypher_read(db, args):
    """Сырой Cypher после is_read_only(); возвращает до MAX_ROWS строк и признак truncated. Запись отвергает. updated: 2026-12-08."""
    q = args.get("query")
    if not is_read_only(q):
        return {"error": "только чтение: одна команда MATCH/RETURN, без CREATE/MERGE/DELETE/SET/CALL и т.п."}
    r = db.execute(q, {})
    rows = r.data[:MAX_ROWS]
    return {"rows": rows, "truncated": len(r.data) > MAX_ROWS}


TOOLS = {
    "graph_stats": (tool_graph_stats, "Размер графа ссылок волта: заметки, связи, сироты.", {}),
    "neighbors": (tool_neighbors, "Кто ссылается на заметку и на кого ссылается она. note = имя или путь без .md.",
                  {"note": {"type": "string"}, "direction": {"type": "string", "enum": ["in", "out", "both"]}}),
    "link_path": (tool_link_path, "Как связаны две заметки: кратчайшая цепочка [[ссылок]] до 6 шагов.",
                  {"a": {"type": "string"}, "b": {"type": "string"}}),
    "orphans": (tool_orphans, "Заметки без входящих ссылок.", {"limit": {"type": "integer"}}),
    "cypher_read": (tool_cypher_read, "Сырой Cypher только для чтения. Узлы (:Note {id, dir, ext}), связи [:LINKS].",
                    {"query": {"type": "string"}}),
}
REQUIRED = {"neighbors": ["note"], "link_path": ["a", "b"], "cypher_read": ["query"]}


def tool_list():
    """Описание инструментов для ответа tools/list (имя, описание, JSON-схема входа). updated: 2026-12-08."""
    return [{"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": p, "required": REQUIRED.get(n, [])}}
            for n, (_f, d, p) in TOOLS.items()]


def handle(db, msg):
    """Один JSON-RPC запрос -> ответ-словарь или None (уведомления без ответа)."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "ожидаю JSON-объект (batch не поддержан)"}}
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None  # notifications/initialized и др.

    def ok(res):
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def err(code, text):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                   "serverInfo": {"name": "vault-graph-canary", "version": "0.1"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tool_list()})
    if method == "tools/call":
        p = msg.get("params")
        p = p if isinstance(p, dict) else {}
        name = p.get("name")
        if name not in TOOLS:
            return err(-32602, f"нет инструмента {name!r}")
        try:
            a = p.get("arguments")
            res = TOOLS[name][0](db, a if isinstance(a, dict) else {})
            is_err = isinstance(res, dict) and "error" in res
        except Exception as e:  # ошибка запроса не должна ронять сервер
            res, is_err = {"error": f"{type(e).__name__}: {e}"}, True
        return ok({"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, default=str)}], "isError": is_err})
    return err(-32601, f"метод не поддержан: {method}")


def serve(store=None, stdin=None, stdout=None):
    """Цикл MCP по stdio: читает по строке JSON-RPC, отвечает через handle(). Граф открыт только для чтения.

    updated: 2026-12-08. target = основная папка графа (не меняется); на старте открываем target или
    target.old, если сборщик убили между переносами. Перед каждым запросом: если target есть и его inode
    не тот, что открыт (новая сборка или мы сидим на .old: у новой папки всегда другой inode), старый db закрывается и
    открывается target (панель r3-r4: иначе процесс навсегда залипал на .old или вчерашнем графе).
    Вход: путь графа и потоки (подменяются в тестах). Выход: код 0, или 2 если графа нет.
    """
    import relate
    target = os.path.abspath(str(store or STORE))

    def pick():
        """Папка для чтения: основная, иначе .old после аварии, иначе None."""
        if os.path.isdir(target):
            return target
        return target + ".old" if os.path.isdir(target + ".old") else None

    def open_checked(path):
        """Открыть граф и вернуть (db, inode) или None, если папку подменили прямо во время открытия.

        Номер папки снимаем ДО открытия и сверяем ПОСЛЕ (панель Codex r5-r6): иначе запомнили бы номер
        новой папки, читая старую, и залипли бы до следующей сборки. Одна функция для старта и обновления.
        read_only=True: без замка писателя (.relate.writer), иначе второй агент и штатный `relate serve`
        падают «storage locked» (замер 08.12).
        """
        before = os.stat(path).st_ino
        d = relate.Database(path, read_only=True)
        if os.stat(path).st_ino == before:
            return d, before
        d.close()
        return None

    opened = None
    for _ in range(3):  # на старте: до трёх попыток, если сборка как раз подменяет папку
        active = pick()
        if active is None:
            break
        try:
            opened = open_checked(active)
        except OSError:
            opened = None
        if opened:
            break
    if not opened:
        sys.stderr.write(f"графа нет: {target}. Запусти: python mcp_server.py --build\n")
        return 2
    db, ino = opened
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            if os.path.isdir(target) and os.stat(target).st_ino != ino:
                fresh = open_checked(target)
                if fresh:  # None = подменили во время открытия: повторим на следующем запросе
                    db.close()
                    db, ino = fresh
        except Exception:
            pass  # миг между двумя rename или сбой открытия: отвечаем по прежнему графу
        try:
            resp = handle(db, json.loads(line))
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    if "--build" in sys.argv:
        try:
            print(json.dumps(build(), ensure_ascii=False))
        except BuildCheckError as e:
            print(f"BUILD CHECK FAILED: {e}", file=sys.stderr)
            sys.exit(3)  # ненулевой код: расписание и сторож видят сбой
    else:
        sys.exit(serve())
