"""Тесты mcp_server.py: защита только-чтения, поиск заметки по имени, 5 инструментов, протокол MCP и общий замок графа.

Machine: MacStudioM4 · Authors: Codex (тесты, чужой вендор) + Claude Code (сборка файла) · 2026-12-08 · S81337
Каждый тест строит крошечный граф во временной папке; настоящий волт и store-mcp не трогаются.
"""
import io
import os
import threading
import json

import pytest
import relate

import mcp_server
from canary import load_graph


@pytest.fixture
def graph_store(tmp_path):
    """Build a graph with a two-hop path, an isolated note, and an external target."""
    store = str(tmp_path / "graph")
    db = relate.Database(store)
    load_graph(
        db,
        {
            "a/Alpha": "a",
            "a/Beta": "a",
            "b/Gamma": "b",
            "b/alpha": "b",
        },
        [
            ("a/Alpha", "a/Beta"),
            ("a/Beta", "b/Gamma"),
            ("a/Beta", "external:x"),
        ],
    )
    del db
    return store


@pytest.fixture
def db(graph_store):
    """Open the test graph through the same database API as the server."""
    return relate.Database(graph_store)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("MATCH (n:Note) RETURN n.id", True),
        ("MATCH (n:Note) RETURN n.id;", True),
        ("RETURN 1; RETURN 2", False),
        ("CREATE (:Note)", False),
        ("MATCH (n:Note) dEtAcH dElEtE n", False),
        ("MATCH (n:Note) SET n.ext = true", False),
        ("RETURN 'CREATE; DELETE', \"MERGE; SET\", `DROP`", True),
        (r"RETURN 'it\'s safe to say DELETE; here'", True),
        ("", False),
        (" \n\t", False),
        (None, False),
        (42, False),
    ],
)
def test_is_read_only(query, expected):
    """Protect the read-only guard against writes, extra statements, and invalid input."""
    assert mcp_server.is_read_only(query) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("b/alpha", ("b/alpha", [])),
        ("A/aLPHA", ("a/Alpha", [])),
        ("alpha", ("a/Alpha", ["b/alpha"])),
        ("Gamma", ("b/Gamma", [])),
        ("  /a/Beta.md  ", ("a/Beta", [])),
        ("missing", (None, [])),
        ("external:x", (None, [])),
    ],
)
def test_resolve_note(db, name, expected):
    """Protect exact matches, case folding, suffix ranking, and external exclusion."""
    assert mcp_server.resolve_note(db, name) == expected


def test_graph_stats(db):
    """Count all links, including the external link, and only internal notes."""
    assert mcp_server.tool_graph_stats(db, {}) == {
        "notes": 4,
        "links": 3,
        "orphans_no_inbound": 2,
    }


@pytest.mark.parametrize(
    ("direction", "expected_links"),
    [
        ({}, {"links_to": ["b/Gamma"], "linked_from": ["a/Alpha"]}),
        ({"direction": "out"}, {"links_to": ["b/Gamma"]}),
        ({"direction": "in"}, {"linked_from": ["a/Alpha"]}),
    ],
)
def test_neighbors(db, direction, expected_links):
    """Protect direction selection and keep external targets out of outgoing neighbors."""
    assert mcp_server.tool_neighbors(db, {"note": "Beta", **direction}) == {
        "note": "a/Beta",
        "other_matches": [],
        **expected_links,
    }


def test_neighbors_reports_alternate_matches(db):
    """Keep ambiguous note names visible to callers so they can disambiguate."""
    assert mcp_server.tool_neighbors(db, {"note": "alpha", "direction": "out"}) == {
        "note": "a/Alpha",
        "other_matches": ["b/alpha"],
        "links_to": ["a/Beta"],
    }


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"note": "missing"}, "заметка не найдена"),
        ({"note": "Beta", "direction": "sideways"}, "direction: in | out | both"),
    ],
)
def test_neighbors_rejects_bad_arguments(db, arguments, message):
    """Return a useful error when the note or direction is invalid."""
    assert message in mcp_server.tool_neighbors(db, arguments)["error"]


def test_link_path_traverses_links_in_reverse(db):
    """Keep shortest paths usable in either direction across directed links."""
    assert mcp_server.tool_link_path(db, {"a": "Gamma", "b": "a/Alpha"}) == {
        "from": "b/Gamma",
        "to": "a/Alpha",
        "path": ["b/Gamma", "a/Beta", "a/Alpha"],
        "note": None,
    }


def test_link_path_distinguishes_disconnected_and_missing_notes(db):
    """Distinguish two known disconnected notes from an unresolved endpoint."""
    disconnected = mcp_server.tool_link_path(db, {"a": "a/Alpha", "b": "b/alpha"})
    assert disconnected["from"] == "a/Alpha"
    assert disconnected["to"] == "b/alpha"
    assert disconnected["path"] is None
    assert disconnected["note"]

    missing = mcp_server.tool_link_path(db, {"a": "a/Alpha", "b": "missing"})
    assert "missing" in missing["error"]


def test_orphans(db):
    """Return internal notes with zero inbound links in ID order and honor the limit."""
    assert mcp_server.tool_orphans(db, {}) == {"orphans": ["a/Alpha", "b/alpha"]}
    assert mcp_server.tool_orphans(db, {"limit": 1}) == {"orphans": ["a/Alpha"]}


def test_cypher_read_returns_rows(db):
    """Preserve dictionary rows and the external flag in a read result."""
    query = "MATCH (n:Note) WHERE n.ext RETURN n.id AS id, n.ext AS ext"
    assert mcp_server.tool_cypher_read(db, {"query": query}) == {
        "rows": [{"id": "external:x", "ext": True}],
        "truncated": False,
    }


def test_cypher_read_caps_rows(db, monkeypatch):
    """Flag truncation when the query returns more rows than the result cap."""
    monkeypatch.setattr(mcp_server, "MAX_ROWS", 2)
    query = "MATCH (n:Note) WHERE NOT n.ext RETURN n.id AS id ORDER BY id"
    assert mcp_server.tool_cypher_read(db, {"query": query}) == {
        "rows": [{"id": "a/Alpha"}, {"id": "a/Beta"}],
        "truncated": True,
    }


def test_cypher_read_rejects_writes_before_execution():
    """Reject writes before touching the database."""
    result = mcp_server.tool_cypher_read(None, {"query": "CREATE (:Note)"})
    assert "только чтение" in result["error"]


def test_handle_initialize():
    """Preserve the protocol version, server identity, and advertised tools capability."""
    assert mcp_server.handle(
        None, {"jsonrpc": "2.0", "id": 0, "method": "initialize"}
    ) == {
        "jsonrpc": "2.0",
        "id": 0,
        "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "vault-graph-canary", "version": "0.1"},
        },
    }


def test_handle_tools_list():
    """Advertise all five tools with their public arguments and required fields."""
    response = mcp_server.handle(
        None, {"jsonrpc": "2.0", "id": "list", "method": "tools/list"}
    )
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == "list"
    tools = response["result"]["tools"]
    expected = {
        "graph_stats": ({}, []),
        "neighbors": (
            {
                "note": {"type": "string"},
                "direction": {"type": "string", "enum": ["in", "out", "both"]},
            },
            ["note"],
        ),
        "link_path": ({"a": {"type": "string"}, "b": {"type": "string"}}, ["a", "b"]),
        "orphans": ({"limit": {"type": "integer"}}, []),
        "cypher_read": ({"query": {"type": "string"}}, ["query"]),
    }
    assert len(tools) == len(expected)
    assert {tool["name"] for tool in tools} == set(expected)
    for tool in tools:
        properties, required = expected[tool["name"]]
        assert tool["description"]
        assert tool["inputSchema"] == {
            "type": "object",
            "properties": properties,
            "required": required,
        }


def call_tool(db, name, arguments=None, request_id="call"):
    return mcp_server.handle(
        db,
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def test_handle_tools_call(db):
    """Pass arguments to the requested tool and wrap its result as MCP text."""
    response = call_tool(db, "neighbors", {"note": "Beta", "direction": "in"})
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == "call"
    result = response["result"]
    assert result["isError"] is False
    (content,) = result["content"]
    assert content["type"] == "text"
    assert json.loads(content["text"]) == {
        "note": "a/Beta",
        "other_matches": [],
        "linked_from": ["a/Alpha"],
    }


def test_handle_unknown_tool():
    """Return the JSON-RPC invalid-params code for an unknown tool."""
    response = call_tool(None, "missing")
    assert response["id"] == "call"
    assert response["error"]["code"] == -32602


def test_handle_unknown_method():
    """Return method-not-found with the original request ID."""
    assert mcp_server.handle(
        None, {"jsonrpc": "2.0", "id": 7, "method": "missing"}
    ) == {
        "jsonrpc": "2.0",
        "id": 7,
        "error": {"code": -32601, "message": "метод не поддержан: missing"},
    }


def test_handle_notification():
    """Suppress the response to an initialized notification without an ID."""
    assert mcp_server.handle(
        None, {"jsonrpc": "2.0", "method": "notifications/initialized"}
    ) is None


def test_handle_query_error_keeps_serving(db):
    """Put a database query error in the tool result and handle the next call."""
    query = "MATCH ("
    assert mcp_server.is_read_only(query)
    failed = call_tool(db, "cypher_read", {"query": query}, request_id=1)
    assert failed["id"] == 1
    assert failed["result"]["isError"] is True
    (content,) = failed["result"]["content"]
    assert content["type"] == "text"
    assert json.loads(content["text"])["error"]

    succeeded = call_tool(db, "graph_stats", request_id=2)
    assert succeeded["id"] == 2
    assert succeeded["result"]["isError"] is False
    assert json.loads(succeeded["result"]["content"][0]["text"]) == {
        "notes": 4,
        "links": 3,
        "orphans_no_inbound": 2,
    }


def test_serve_json_lines(graph_store):
    """Read three JSON messages, ignore the notification, and recover from garbage."""
    initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    tool_call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "graph_stats"},
    }
    stdin = io.StringIO(
        "\n".join(
            [json.dumps(initialize), json.dumps(notification), "garbage", json.dumps(tool_call)]
        )
        + "\n"
    )
    stdout = io.StringIO()

    assert mcp_server.serve(store=graph_store, stdin=stdin, stdout=stdout) == 0

    initialized, parse_error, stats = map(json.loads, stdout.getvalue().splitlines())
    assert initialized["id"] == 1
    assert initialized["result"]["protocolVersion"] == "2024-11-05"
    assert parse_error == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32700, "message": "parse error"},
    }
    assert stats["id"] == 2
    assert stats["result"]["isError"] is False
    assert json.loads(stats["result"]["content"][0]["text"]) == {
        "notes": 4,
        "links": 3,
        "orphans_no_inbound": 2,
    }

def test_serve_reads_store_while_writer_is_open(tmp_path):
    """Protect shared-store serving by keeping the writer lock held during reads."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes / "b.md").write_text("# B\n", encoding="utf-8")
    store = str(tmp_path / "store")
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    tool_call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "graph_stats"},
    }
    stdin = io.StringIO(json.dumps(initialize) + "\n" + json.dumps(tool_call) + "\n")
    stdout = io.StringIO()

    writer = relate.Database(store)
    try:
        assert mcp_server.serve(store=store, stdin=stdin, stdout=stdout) == 0

        _, stats = map(json.loads, stdout.getvalue().splitlines())
        assert stats["id"] == tool_call["id"]
        assert stats["result"]["isError"] is False
        assert json.loads(stats["result"]["content"][0]["text"])["notes"] == 2
    finally:
        writer.close()


def test_neighbors_out_keeps_internal_target_after_external_links(tmp_path):
    """Защищает живую цель от вытеснения внешними ссылками до применения лимита."""
    db = relate.Database(str(tmp_path / "g"))
    notes = {"n/Source": "n", "n/Live": "n"}
    edges = [("n/Source", f"external:{i}") for i in range(60)]
    edges.append(("n/Source", "n/Live"))
    load_graph(db, notes, edges)

    result = mcp_server.tool_neighbors(
        db, {"note": "n/Source", "direction": "out"}
    )

    assert result["links_to"] == ["n/Live"]


def test_is_read_only_rejects_comments():
    """Защищает запрет на строчные и блочные комментарии в Cypher."""
    assert mcp_server.is_read_only("MATCH (n) // comment\nRETURN n") is False
    assert mcp_server.is_read_only("MATCH (n) /* comment */ RETURN n") is False


def test_handle_rejects_non_object_messages():
    """Защищает возврат ошибки JSON-RPC -32600 для массива и числа."""
    for message in ([], 1):
        response = mcp_server.handle(None, message)

        assert response["error"]["code"] == -32600


def test_handle_tools_call_rejects_list_params():
    """Защищает возврат ошибки параметров, когда params передан массивом."""
    response = mcp_server.handle(
        None, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []}
    )

    assert response["error"]["code"] == -32602


def test_handle_tools_call_treats_list_arguments_as_empty(tmp_path):
    """Защищает вызов инструмента, когда arguments передан массивом."""
    db = relate.Database(str(tmp_path / "g"))
    load_graph(db, {"n/Isolated": "n"}, [])

    response = mcp_server.handle(
        db,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "orphans", "arguments": []},
        },
    )

    result = response["result"]
    assert result["isError"] is False
    (content,) = result["content"]
    assert json.loads(content["text"]) == {"orphans": ["n/Isolated"]}


def test_tool_orphans_returns_list_for_invalid_limits(tmp_path):
    """Защищает выдачу списка сирот при limit=None и limit='abc'."""
    db = relate.Database(str(tmp_path / "g"))
    load_graph(db, {"n/Isolated": "n"}, [])

    for limit in (None, "abc"):
        assert mcp_server.tool_orphans(db, {"limit": limit}) == {
            "orphans": ["n/Isolated"],
        }


def test_build_replaces_existing_store_with_stale_backup(tmp_path):
    """Защищает повторную сборку при оставшейся непустой папке store.old."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("# A\n", encoding="utf-8")
    store = str(tmp_path / "store")
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    stale_backup = tmp_path / "store.old"
    stale_backup.mkdir()
    (stale_backup / "leftover").write_text("stale", encoding="utf-8")
    (notes / "b.md").write_text("# B\n", encoding="utf-8")

    assert mcp_server.build(vault=str(vault), dirs=["n"], store=store)["notes"] == 2

    db = relate.Database(store, read_only=True)
    assert mcp_server.tool_graph_stats(db, {})["notes"] == 2


def test_serve_reads_rebuilt_store_between_requests(tmp_path):
    """Защищает выдачу свежего graph_stats после замены папки на ходу."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("# A\n", encoding="utf-8")
    store = str(tmp_path / "store")
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    def requests():
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "graph_stats"},
        }
        yield json.dumps(request) + "\n"

        (notes / "b.md").write_text("# B\n", encoding="utf-8")
        mcp_server.build(vault=str(vault), dirs=["n"], store=store)

        request["id"] = 2
        yield json.dumps(request) + "\n"

    stdout = io.StringIO()
    assert mcp_server.serve(store=store, stdin=requests(), stdout=stdout) == 0

    before, after = map(json.loads, stdout.getvalue().splitlines())
    for response, expected_notes in ((before, 1), (after, 2)):
        assert response["id"] == expected_notes
        result = response["result"]
        assert result["isError"] is False
        (content,) = result["content"]
        assert json.loads(content["text"])["notes"] == expected_notes

def test_build_creates_store_parent_and_accepts_trailing_slash(tmp_path, monkeypatch):
    """Защищает первую сборку без родительской папки и повторную со слэшем."""
    store = tmp_path / "missing" / "store"
    notes = {"n/A": "n", "n/B": "n"}
    edges = [("n/A", "n/B")]
    monkeypatch.setattr("canary.scan", lambda *_: (notes, edges, 0))

    assert not store.parent.exists()
    assert mcp_server.build(store=str(store)) == {
        "notes": 2,
        "edges": 1,
        "store": str(store),
    }
    assert store.is_dir()

    notes["n/C"] = "n"
    assert mcp_server.build(store=str(store) + "/") == {
        "notes": 3,
        "edges": 1,
        "store": str(store),
    }
    assert not (store / ".old").exists()
    assert not store.with_name("store.old").exists()


def test_build_keeps_previous_graph_when_half_the_links_are_missing(tmp_path, monkeypatch):
    """Защищает старый граф, если при записи нового теряется половина рёбер."""
    store = str(tmp_path / "store")
    notes = {"n/A": "n", "n/B": "n", "n/C": "n"}
    edges = [("n/A", "n/B"), ("n/B", "n/C")]
    monkeypatch.setattr("canary.scan", lambda *_: (notes, edges, 0))
    mcp_server.build(store=store)

    def load_half(db, notes, edges):
        load_graph(db, notes, edges[: len(edges) // 2])

    monkeypatch.setattr("canary.load_graph", load_half)
    with pytest.raises(mcp_server.BuildCheckError):
        mcp_server.build(store=store)

    db = relate.Database(store, read_only=True)
    try:
        assert mcp_server.tool_graph_stats(db, {}) == {
            "notes": 3,
            "links": 2,
            "orphans_no_inbound": 1,
        }
    finally:
        db.close()


def test_build_restores_previous_graph_when_install_rename_fails(tmp_path, monkeypatch):
    """Защищает возврат старого графа, если перенос нового в store падает."""
    store = str(tmp_path / "store")
    backup = store + ".old"
    notes = {"n/A": "n", "n/B": "n"}
    edges = [("n/A", "n/B")]
    monkeypatch.setattr("canary.scan", lambda *_: (notes, edges, 0))
    mcp_server.build(store=store)
    notes["n/C"] = "n"
    edges.append(("n/B", "n/C"))

    real_rename = os.rename

    def fail_install(src, dst):
        if dst == store and src != backup:
            assert os.path.isdir(backup)
            assert not os.path.exists(store)
            raise OSError("test install failure")
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", fail_install)
    with pytest.raises(OSError, match="test install failure"):
        mcp_server.build(store=store)

    assert os.path.isdir(store)
    assert not os.path.exists(backup)
    db = relate.Database(store, read_only=True)
    try:
        assert mcp_server.tool_graph_stats(db, {}) == {
            "notes": 2,
            "links": 1,
            "orphans_no_inbound": 1,
        }
    finally:
        db.close()


def test_handle_serializes_non_json_cypher_values(monkeypatch):
    """Защищает успешный ответ tools/call, когда значение нельзя записать в JSON напрямую."""
    value = object()
    _, description, schema = mcp_server.TOOLS["cypher_read"]
    monkeypatch.setitem(
        mcp_server.TOOLS, "cypher_read", (lambda *_: {"x": value}, description, schema)
    )

    response = mcp_server.handle(
        None,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "cypher_read", "arguments": {"query": "RETURN 1"}},
        },
    )

    assert response["id"] == 1
    result = response["result"]
    assert result["isError"] is False
    (content,) = result["content"]
    assert content["type"] == "text"
    assert json.loads(content["text"]) == {"x": str(value)}


def test_link_path_uses_internal_route_when_external_shortcut_exists(tmp_path):
    """Защищает живой путь от потери из-за более короткого пути через внешний узел."""
    notes = {f"n/{name}": "n" for name in ("A", "B", "C", "D")}
    edges = [
        ("n/A", "n/C"),
        ("n/C", "n/D"),
        ("n/D", "n/B"),
        ("n/A", "external:x"),
        ("n/B", "external:x"),
    ]
    db = relate.Database(str(tmp_path / "g"))
    try:
        load_graph(db, notes, edges)
        result = mcp_server.tool_link_path(db, {"a": "A", "b": "B"})
        assert result["path"] == ["n/A", "n/C", "n/D", "n/B"]
    finally:
        db.close()


def test_serve_reads_backup_after_interrupted_build(tmp_path):
    """Защищает чтение последнего рабочего графа при остановке сборщика между переносами."""
    vault = tmp_path / "vault"
    notes_dir = vault / "n"
    notes_dir.mkdir(parents=True)
    (notes_dir / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes_dir / "b.md").write_text("# B\n", encoding="utf-8")
    store = str(tmp_path / "store")
    backup = store + ".old"

    mcp_server.build(vault=str(vault), dirs=["n"], store=store)
    os.rename(store, backup)
    assert not os.path.exists(store)
    assert os.path.isdir(backup)

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "graph_stats", "arguments": {}},
        },
    ]
    stdin = io.StringIO("".join(json.dumps(request) + "\n" for request in requests))
    stdout = io.StringIO()

    assert mcp_server.serve(store=store, stdin=stdin, stdout=stdout) == 0
    initialized, called = map(json.loads, stdout.getvalue().splitlines())
    assert initialized["id"] == 1
    assert "result" in initialized
    assert called["id"] == 2
    assert called["result"]["isError"] is False
    stats = json.loads(called["result"]["content"][0]["text"])
    assert stats["notes"] == 2


def test_build_replaces_backup_after_interrupted_build(tmp_path):
    """Защищает установку свежего графа и уборку .old при следующей сборке."""
    vault = tmp_path / "vault"
    notes_dir = vault / "n"
    notes_dir.mkdir(parents=True)
    (notes_dir / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes_dir / "b.md").write_text("# B\n", encoding="utf-8")
    store = str(tmp_path / "store")
    backup = store + ".old"

    mcp_server.build(vault=str(vault), dirs=["n"], store=store)
    os.rename(store, backup)
    assert not os.path.exists(store)
    assert os.path.isdir(backup)

    (notes_dir / "c.md").write_text("[[a]]\n", encoding="utf-8")
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    assert os.path.isdir(store)
    assert not os.path.exists(backup)
    db = relate.Database(store, read_only=True)
    try:
        assert mcp_server.tool_graph_stats(db, {}) == {
            "notes": 3,
            "links": 2,
            "orphans_no_inbound": 1,
        }
    finally:
        db.close()

def test_build_restores_old_graph_when_install_fails(tmp_path, monkeypatch):
    """Защищает проверенный граф от потери после прерванной сборки и сбоя замены."""
    vault = tmp_path / "vault"
    notes_dir = vault / "n"
    notes_dir.mkdir(parents=True)
    (notes_dir / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes_dir / "b.md").write_text("b\n", encoding="utf-8")

    store = os.path.abspath(tmp_path / "store-mcp")
    old_store = store + ".old"
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)
    os.rename(store, old_store)
    (notes_dir / "c.md").write_text("c\n", encoding="utf-8")

    real_rename = os.rename

    def fail_install(src, dst, **kwargs):
        src, dst = os.fsdecode(src), os.fsdecode(dst)
        if "store-mcp-new-" in src or (dst == store and src != old_store):
            raise OSError("new graph installation failed")
        return real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_install)
    with pytest.raises(OSError, match="new graph installation failed"):
        mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    assert os.path.isdir(store)
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "graph_stats", "arguments": {}},
    }
    stdout = io.StringIO()
    assert mcp_server.serve(
        store=store, stdin=io.StringIO(json.dumps(request) + "\n"), stdout=stdout
    ) == 0
    result = json.loads(stdout.getvalue())["result"]
    assert result["isError"] is False
    assert json.loads(result["content"][0]["text"])["notes"] == 2

def test_serve_switches_from_backup_to_rebuilt_store(tmp_path):
    """Защищает чтение графа из .old после сбоя и переход на свежий граф без перезапуска."""
    vault = tmp_path / "vault"
    notes_dir = vault / "n"
    notes_dir.mkdir(parents=True)
    (notes_dir / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes_dir / "b.md").write_text("# B\n", encoding="utf-8")
    store = str(tmp_path / "store")

    mcp_server.build(vault=str(vault), dirs=["n"], store=store)
    os.rename(store, store + ".old")

    def requests():
        yield json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {},
        }) + "\n"

        stats_request = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "graph_stats", "arguments": {}},
        }
        yield json.dumps(stats_request) + "\n"

        (notes_dir / "c.md").write_text("# C\n", encoding="utf-8")
        mcp_server.build(vault=str(vault), dirs=["n"], store=store)
        yield json.dumps({**stats_request, "id": 3}) + "\n"

    stdout = io.StringIO()
    assert mcp_server.serve(store=store, stdin=requests(), stdout=stdout) == 0

    initialized, before, after = map(json.loads, stdout.getvalue().splitlines())
    assert initialized["id"] == 1
    assert "result" in initialized
    for response, request_id, expected_notes in ((before, 2, 2), (after, 3, 3)):
        assert response["id"] == request_id
        result = response["result"]
        assert result["isError"] is False
        (content,) = result["content"]
        assert json.loads(content["text"])["notes"] == expected_notes

def test_serve_retries_when_store_is_rebuilt_during_reopen(tmp_path, monkeypatch):
    """Защищает от залипания на старом графе при пересборке во время открытия."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    store = str(tmp_path / "store")

    def build_with_notes(*names):
        for name in names:
            (notes / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
        mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    build_with_notes("a", "b")
    real_database = relate.Database
    rebuild_on_open = False

    def wrapper(path, *args, **kwargs):
        nonlocal rebuild_on_open
        db = real_database(path, *args, **kwargs)
        if rebuild_on_open and os.fspath(path) == store and kwargs.get("read_only"):
            rebuild_on_open = False
            build_with_notes("d")
        return db

    monkeypatch.setattr(relate, "Database", wrapper)

    def requests():
        nonlocal rebuild_on_open
        for request_id in (1, 2, 3):
            if request_id == 2:
                build_with_notes("c")
                rebuild_on_open = True
            yield json.dumps({
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": "graph_stats"},
            }) + "\n"

    stdout = io.StringIO()
    # Не даём файловой системе выдать inode первого графа четвёртой сборке.
    initial_store_fd = os.open(store, os.O_RDONLY)
    try:
        assert mcp_server.serve(store=store, stdin=requests(), stdout=stdout) == 0
    finally:
        os.close(initial_store_fd)

    first, _, third = map(json.loads, stdout.getvalue().splitlines())
    for response, request_id, expected_notes in ((first, 1, 2), (third, 3, 4)):
        assert response["id"] == request_id
        result = response["result"]
        assert result["isError"] is False
        (content,) = result["content"]
        assert json.loads(content["text"])["notes"] == expected_notes


def test_serve_retries_when_store_is_rebuilt_during_startup(tmp_path, monkeypatch):
    """Защищает от чтения старого графа, если сборка меняет папку во время запуска serve()."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes / "b.md").write_text("# b\n", encoding="utf-8")
    store = os.path.abspath(tmp_path / "store")
    assert mcp_server.build(vault=str(vault), dirs=["n"], store=store)["notes"] == 2

    real_database = relate.Database
    rebuild_on_open = True

    def open_and_rebuild(path, *args, **kwargs):
        nonlocal rebuild_on_open
        db = real_database(path, *args, **kwargs)
        if rebuild_on_open and os.fspath(path) == store:
            rebuild_on_open = False
            (notes / "c.md").write_text("# c\n", encoding="utf-8")
            assert mcp_server.build(vault=str(vault), dirs=["n"], store=store)["notes"] == 3
        return db

    monkeypatch.setattr(relate, "Database", open_and_rebuild)

    initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    graph_stats = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "graph_stats"},
    }
    stdin = io.StringIO("\n".join(map(json.dumps, (initialize, graph_stats))) + "\n")
    stdout = io.StringIO()

    assert mcp_server.serve(store=store, stdin=stdin, stdout=stdout) == 0
    initialized, stats = map(json.loads, stdout.getvalue().splitlines())
    assert initialized["id"] == 1
    assert stats["id"] == 2
    assert stats["result"]["isError"] is False
    (content,) = stats["result"]["content"]
    assert json.loads(content["text"])["notes"] == 3


def test_build_rejects_reversed_link(tmp_path, monkeypatch):
    """Защищает сверку пар (панель Codex r8): перевёрнутая связь при том же числе связей отклоняется, старый граф цел."""
    import canary

    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes / "b.md").write_text("# b\n", encoding="utf-8")
    (notes / "c.md").write_text("[[b]]\n", encoding="utf-8")
    store = str(tmp_path / "store")

    mcp_server.build(str(vault), dirs=["n"], store=store)

    db = relate.Database(store, read_only=True)
    try:
        links = db.execute(
            "MATCH (a:Note)-[:LINKS]->(b:Note) RETURN a.id AS s, b.id AS d"
        ).data
    finally:
        db.close()

    assert len(links) == 2
    source, destination = links[0]["s"], links[0]["d"]
    assert source != destination
    original_load_graph = canary.load_graph

    def load_graph_with_reversed_link(db, notes, edges):
        corrupted_edges = list(edges)
        index = corrupted_edges.index((source, destination))
        corrupted_edges[index] = (destination, source)
        return original_load_graph(db, notes, corrupted_edges)

    monkeypatch.setattr(canary, "load_graph", load_graph_with_reversed_link)
    with pytest.raises(mcp_server.BuildCheckError):
        mcp_server.build(str(vault), dirs=["n"], store=store)

    db = relate.Database(store, read_only=True)
    try:
        result = db.execute(
            f"MATCH (a:Note {{id: {json.dumps(source)}}})"
            f"-[:LINKS]->(b:Note {{id: {json.dumps(destination)}}}) "
            "RETURN count(b) AS c"
        ).data
        assert result[0]["c"] == 1
    finally:
        db.close()


def test_concurrent_builds_are_serialized(tmp_path, monkeypatch):
    """Защищает замок flock (панель Codex r7-r8): две настоящие сборки не идут одновременно и не делят store.old."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (notes / "b.md").write_text("# b\n", encoding="utf-8")
    store = str(tmp_path / "store")

    original_build_locked = mcp_server._build_locked
    counter_lock = threading.Lock()
    start = threading.Barrier(2)
    active = 0
    max_active = 0
    errors = [None, None]

    def tracked_build_locked(*args, **kwargs):
        nonlocal active, max_active
        with counter_lock:
            active += 1
            max_active = max(max_active, active)
        try:
            threading.Event().wait(0.3)
            with counter_lock:
                assert max_active == 1
            return original_build_locked(*args, **kwargs)
        finally:
            with counter_lock:
                active -= 1

    def run_build(index):
        try:
            start.wait()
            mcp_server.build(str(vault), dirs=["n"], store=store)
        except BaseException as exc:
            errors[index] = exc

    monkeypatch.setattr(mcp_server, "_build_locked", tracked_build_locked)
    threads = [
        threading.Thread(target=run_build, args=(index,)) for index in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == [None, None], errors
    assert max_active == 1

    db = relate.Database(store, read_only=True)
    try:
        response = mcp_server.handle(
            db,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "graph_stats", "arguments": {}},
            },
        )
        assert json.loads(response["result"]["content"][0]["text"])["notes"] == 2
    finally:
        db.close()


def test_build_rejects_replaced_isolated_note(tmp_path, monkeypatch):
    """Защищает сверку ID заметок: подмена заметки без связей отклоняется, старый граф сохраняет c."""
    import canary

    vault = tmp_path / "vault"
    folder = vault / "n"
    folder.mkdir(parents=True)
    (folder / "a.md").write_text("[[b]]\n", encoding="utf-8")
    (folder / "b.md").write_text("# b\n", encoding="utf-8")
    (folder / "c.md").write_text("# c\n", encoding="utf-8")
    store = str(tmp_path / "store")

    mcp_server.build(str(vault), dirs=["n"], store=store)
    notes, edges, _ = canary.scan(str(vault), ["n"])
    linked_ids = {note_id for source, target in edges for note_id in (source, target)}
    (c_id,) = notes.keys() - linked_ids
    load_graph = canary.load_graph

    def load_with_replacement(db, notes, edges):
        replaced_notes = dict(notes)
        directory = replaced_notes.pop(c_id)
        replaced_notes[c_id + "-replacement"] = directory
        return load_graph(db, replaced_notes, edges)

    monkeypatch.setattr(canary, "load_graph", load_with_replacement)

    with pytest.raises(mcp_server.BuildCheckError):
        mcp_server.build(str(vault), dirs=["n"], store=store)

    db = relate.Database(store, read_only=True)
    try:
        rows = db.execute(
            f"MATCH (n:Note) WHERE n.id = {json.dumps(c_id)} RETURN n.id AS id"
        ).data
        assert rows == [{"id": c_id}]
    finally:
        db.close()


def test_handle_orphans_clamps_zero_limit_to_one(tmp_path):
    """Защищает выдачу ровно одной строки при limit=0 и двух сиротах."""
    vault = tmp_path / "vault"
    notes = vault / "n"
    notes.mkdir(parents=True)
    (notes / "a.md").write_text("# A\n", encoding="utf-8")
    (notes / "b.md").write_text("# B\n", encoding="utf-8")
    store = str(tmp_path / "store")
    mcp_server.build(vault=str(vault), dirs=["n"], store=store)

    db = relate.Database(store, read_only=True)
    try:
        response = mcp_server.handle(
            db,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "orphans", "arguments": {"limit": 0}},
            },
        )
        result = response["result"]
        assert result["isError"] is False
        assert json.loads(result["content"][0]["text"]) == {"orphans": ["n/a"]}
    finally:
        db.close()
