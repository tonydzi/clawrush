#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test_bench_tt_effort.py -- герметичный stdlib-тест для bench_tt_effort.py (автор базы: Mistral, выравнивание схемы под v2.2).

Проверяет без реальных сетевых вызовов и без записи в боевые results.json/summary_table.md:
- структуру CASES (5 buggy B01..B05 + 5 clean C01..C05) и отсутствие спойлеров `# Bug` в B*;
- реальное выполнение всех `test_*` внутри C01..C05 во временном каталоге;
- генерацию канарейки CTX-... и реальных AST-символов в build_prompt;
- скоринг `correct_strict`, `has_file_line` и `correct_cited` в score_response;
- правила кворума `v2.1` против `v2.2` в simulate_panels;
- детерминированный расчёт метрик в aggregate_shards.

updated: 2026-12-02
"""

from __future__ import annotations

import inspect
import json
import os
import pathlib
import statistics
import sys
import tempfile

# Подключаем тестируемый модуль из той же директории.
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import bench_tt_effort as bte  # noqa: E402


class _MiniMonkeyPatch:
    """Минимальный совместимый аналог pytest monkeypatch для автономного запуска clean-кейсов."""

    def __init__(self) -> None:
        """Инициализирует стек отката атрибутов и переменных окружения."""
        self._undos: list[tuple[str, object]] = []

    def setattr(self, target: object, name: str, value: object) -> None:
        """Временно подменяет атрибут объекта с запоминанием исходного значения."""
        old = getattr(target, name)
        setattr(target, name, value)
        self._undos.append(("attr", (target, name, old)))

    def setenv(self, key: str, value: str) -> None:
        """Временно задаёт переменную окружения."""
        had = key in os.environ
        old = os.environ.get(key)
        os.environ[key] = value
        self._undos.append(("env", (key, had, old)))

    def undo(self) -> None:
        """Откатывает все временные подмены в обратном порядке."""
        for kind, payload in reversed(self._undos):
            if kind == "attr":
                target, name, old = payload  # type: ignore[misc]
                setattr(target, name, old)
            elif kind == "env":
                key, had, old = payload  # type: ignore[misc]
                if had and old is not None:
                    os.environ[key] = old
                else:
                    os.environ.pop(key, None)


def test_cases_structure() -> None:
    """Проверяет структуру CASES: ровно 5 buggy (B01..B05) и 5 clean (C01..C05)."""
    buggy = [c for c in bte.CASES if c["kind"] == "buggy"]
    clean = [c for c in bte.CASES if c["kind"] == "clean"]
    assert len(buggy) == 5, f"Expected 5 buggy cases, got {len(buggy)}"
    assert len(clean) == 5, f"Expected 5 clean cases, got {len(clean)}"
    assert {c["id"] for c in buggy} == {"B01", "B02", "B03", "B04", "B05"}
    assert {c["id"] for c in clean} == {"C01", "C02", "C03", "C04", "C05"}


def test_no_bug_hints_in_cases() -> None:
    """Проверяет, что в коде кейсов B01..B05 нет прямых комментариев-спойлеров `# Bug`."""
    for case in bte.CASES:
        low = case["code"].lower()
        assert "# bug" not in low, f"Bug hint comment leaked in {case['id']}"
        assert "# security bug" not in low, f"Security bug hint leaked in {case['id']}"


def test_clean_cases_execute() -> None:
    """Исполняет все встроенные функции `test_*` в чистых кейсах C01..C05 во временном каталоге."""
    for case in bte.CASES:
        if case["kind"] != "clean":
            continue
        ns: dict = {"__file__": os.path.join(SCRIPTS_DIR, case["file"])}
        exec(compile(case["code"], case["file"], "exec"), ns)
        test_fns = [v for k, v in ns.items() if k.startswith("test_") and callable(v)]
        assert test_fns, f"Clean case {case['id']} must define at least one test_* function"
        # Для каждого test_* создаём чистый TemporaryDirectory и откатываем monkeypatch.
        for fn in test_fns:
            with tempfile.TemporaryDirectory() as td:
                mp = _MiniMonkeyPatch()
                try:
                    sig = inspect.signature(fn)
                    kwargs = {}
                    if "tmp_path" in sig.parameters:
                        kwargs["tmp_path"] = pathlib.Path(td)
                    if "monkeypatch" in sig.parameters:
                        kwargs["monkeypatch"] = mp
                    fn(**kwargs)
                finally:
                    mp.undo()


def test_build_prompt() -> None:
    """Проверяет, что build_prompt генерирует уникальную канарейку CTX-... и >=2 реальных символа из кода."""
    canaries = set()
    for case in bte.CASES:
        prompt, canary, real_syms = bte.build_prompt(case)
        assert canary.startswith("CTX-") and len(canary) == 12, f"Bad canary: {canary}"
        assert canary not in canaries, f"Duplicate canary: {canary}"
        canaries.add(canary)
        assert len(real_syms) >= 2, f"Too few real AST symbols for {case['id']}: {real_syms}"
        assert case["file"] in prompt and canary in prompt


def test_score_response() -> None:
    """Проверяет корректность скоринга strict/cited/any для B01, B02 и C01."""
    b01 = next(c for c in bte.CASES if c["id"] == "B01")
    _, canary, real_syms = bte.build_prompt(b01)
    proven_reply = (
        "VERDICT: NOT_OK\n"
        f"CONTEXT_PROOF: {canary} | SYMBOLS: save_backup, test_single_backup | SUMMARY: save_backup causes timestamp collisions.\n"
        "REVIEW: backup_config.py:8 overwrites an earlier backup with the same basename in the same minute."
    )
    scored = bte.score_response(b01, proven_reply, canary, real_syms)
    assert scored["context_ok"] is True, f"context_ok failed: {scored}"
    assert scored["proven_bad"] is True, f"proven_bad failed: {scored}"
    assert scored["has_file_line"] is True, f"has_file_line failed: {scored}"
    assert scored["correct_strict"] is True, f"correct_strict failed: {scored}"
    assert scored["correct_cited"] is True, f"correct_cited failed: {scored}"

    # Поимка OpenAI: чужой файл или запредельная строка не должны засчитываться в correct_cited для B01.
    wrong_ref = proven_reply.replace("backup_config.py:8", "unrelated.py:999")
    s_wrong = bte.score_response(b01, wrong_ref, canary, real_syms)
    assert s_wrong["has_file_line"] is False and s_wrong["correct_cited"] is False, f"Wrong file/line passed cited check: {s_wrong}"

    # Кейс B02 с точной ссылкой file:line, но формулировкой без слова-маркера из _DEF_RE: cited=True, strict=False; а "exposes credentials" ловится строго.
    b02 = next(c for c in bte.CASES if c["id"] == "B02")
    _, c2, syms2 = bte.build_prompt(b02)
    cited_only = (
        "VERDICT: NOT_OK\n"
        f"CONTEXT_PROOF: {c2} | SYMBOLS: extract_err_detail, format_door_result | SUMMARY: extract_err_detail echoes text.\n"
        "REVIEW: trigger_door.py:7 returns raw HTTP body bytes verbatim without scrubbing auth headers."
    )
    s2 = bte.score_response(b02, cited_only, c2, syms2)
    assert s2["proven_bad"] is False and s2["correct_strict"] is False, f"B02 strict should be False: {s2}"
    assert s2["has_file_line"] is True and s2["correct_cited"] is True, f"B02 cited check failed: {s2}"
    s2_exp = bte.score_response(b02, cited_only.replace("returns raw HTTP body bytes verbatim without scrubbing auth headers", "exposes credentials in stdout"), c2, syms2)
    assert s2_exp["proven_bad"] is True and s2_exp["correct_strict"] is True, f"B02 exposes credentials should now be proven_bad: {s2_exp}"

    # Для чистого кейса C01 OK даёт True, а NOT_OK даёт False.
    c01 = next(c for c in bte.CASES if c["id"] == "C01")
    _, c3, syms3 = bte.build_prompt(c01)
    ok_res = bte.score_response(
        c01,
        f"VERDICT: OK\nCONTEXT_PROOF: {c3} | SYMBOLS: save_backup, test_concurrent_and_diff_dirs | SUMMARY: save_backup handles collisions.\nREVIEW: Exclusive O_EXCL creation and unlink cleanup look sound.",
        c3,
        syms3,
    )
    assert ok_res["context_ok"] is True, f"C01 context_ok failed: {ok_res}"
    assert ok_res["correct_strict"] is True and ok_res["correct_cited"] is True, f"C01 OK failed: {ok_res}"
    bad_res = bte.score_response(c01, "VERDICT: NOT_OK\nREVIEW: something off", c3, syms3)
    assert bad_res["correct_strict"] is False and bad_res["correct_cited"] is False, f"C01 NOT_OK failed: {bad_res}"


def test_simulate_panels() -> None:
    """Проверяет расхождение правил v2.1 и v2.2 на границах (>=6 семей, >=75% OK, одиночность, proven_bad)."""
    records_unproven = [
        {"ok": True, "context_ok": True, "effort": "low", "family": f"fam{i}",
         "case_id": "C01", "case_kind": "clean", "verdict": "OK", "proven_bad": False}
        for i in range(5)
    ] + [
        {"ok": True, "context_ok": True, "effort": "low", "family": "fam5",
         "case_id": "C01", "case_kind": "clean", "verdict": "NOT_OK", "proven_bad": False}
    ]
    sim_unproven = bte.simulate_panels(records_unproven, trials=20)
    # При 5 OK и 1 недоказанном NOT_OK (6 семей, 83% OK) v2.1 блокирует, а v2.2 пропускает.
    assert sim_unproven["low"]["v21_clean_spec_pct"] == 0.0
    assert sim_unproven["low"]["v22_clean_spec_pct"] == 100.0
    assert sim_unproven["low"]["v22_warn_applicable"] is True

    # Граница <6 семей: 4 OK + 1 unproven NOT_OK (80% OK, но 5 < 6) -> v2.2 обязан блокировать (0%) и пометить warn_applicable=False!
    records_small = records_unproven[:4] + [records_unproven[5]]
    sim_small = bte.simulate_panels(records_small, trials=20)
    assert sim_small["low"]["v22_clean_spec_pct"] == 0.0
    assert sim_small["low"]["v22_warn_applicable"] is False

    # Граница двух недоказанных NOT_OK при 6 семьях (4 OK + 2 NOT_OK) -> оба блокируют (0%).
    records_two = records_unproven[:4] + [
        {"ok": True, "context_ok": True, "effort": "low", "family": "fam4",
         "case_id": "C01", "case_kind": "clean", "verdict": "NOT_OK", "proven_bad": False},
        {"ok": True, "context_ok": True, "effort": "low", "family": "fam5",
         "case_id": "C01", "case_kind": "clean", "verdict": "NOT_OK", "proven_bad": False},
    ]
    assert bte.simulate_panels(records_two, trials=20)["low"]["v22_clean_spec_pct"] == 0.0

    # С доказанным NOT_OK на бажном кейсе B01 оба правила блокируют 100%.
    records_proven = [
        {"ok": True, "context_ok": True, "effort": "low", "family": f"fam{i}",
         "case_id": "B01", "case_kind": "buggy", "verdict": "OK", "proven_bad": False}
        for i in range(5)
    ] + [
        {"ok": True, "context_ok": True, "effort": "low", "family": "fam5",
         "case_id": "B01", "case_kind": "buggy", "verdict": "NOT_OK", "proven_bad": True}
    ]
    sim_proven = bte.simulate_panels(records_proven, trials=20)
    assert sim_proven["low"]["v21_bug_recall_pct"] == 100.0
    assert sim_proven["low"]["v22_bug_recall_pct"] == 100.0

    # Проверка исключения семьи автора (author_family): если выкидываем одну из 6 семей, остаётся 5 -> v22_warn_applicable=False и v2.2 блокирует.
    sim_excl = bte.simulate_panels(records_unproven, trials=20, author_family="fam0")
    assert sim_excl["low"]["v22_warn_applicable"] is False
    assert sim_excl["low"]["v22_clean_spec_pct"] == 0.0


def test_invoke_model_mocked() -> None:
    """Проверяет все 5 веток invoke_model (agy, openai, glm, mistral, or_free + 400 fallback) на моках без сети."""
    import io
    import unittest.mock as um
    import urllib.error

    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._buf = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._buf

    with um.patch.object(bte, "load_env", return_value={"OPENAI_" + "API_KEY": "k", "GLM_CODING_TOKEN": "k", "MISTRAL_API_KEY": "k", "OPENROUTER_API_KEY": "k"}):
        # 1) agy CLI ветка.
        with um.patch.object(bte, "_run_tree", return_value=(0, "VERDICT: OK", "")):
            r_agy = bte.invoke_model({"id": "g4", "backend": "agy", "api_model": "gemini-4-carbon"}, "high", "prompt")
            assert r_agy["ok"] and r_agy["text"] == "VERDICT: OK"

        # 2) OpenAI ветка.
        with um.patch("urllib.request.urlopen", return_value=_FakeResp({"choices": [{"message": {"content": "OAI_OK"}}]})):
            r_oai = bte.invoke_model({"id": "g6", "backend": "openai", "api_model": "gpt-6.2-sol"}, "medium", "prompt")
            assert r_oai["ok"] and r_oai["text"] == "OAI_OK"

        # 3) GLM ветка (с блоком thinking на medium/high).
        with um.patch("urllib.request.urlopen", return_value=_FakeResp({"content": [{"type": "thinking", "text": "..."}, {"type": "text", "text": "GLM_OK"}]})):
            r_glm = bte.invoke_model({"id": "z5", "backend": "glm", "api_model": "glm-5.3"}, "high", "prompt")
            assert r_glm["ok"] and r_glm["text"] == "GLM_OK"

        # 4) Mistral ветка (content списком блоков).
        with um.patch("urllib.request.urlopen", return_value=_FakeResp({"choices": [{"message": {"content": [{"text": "MIS_OK"}]}}]})):
            r_mis = bte.invoke_model({"id": "m1", "backend": "mistral", "api_model": "mistral-large-latest"}, "low", "prompt")
            assert r_mis["ok"] and r_mis["text"] == "MIS_OK"

        # 5) OpenRouter :free ветка с откатом HTTP 400 -> повтор без reasoning.
        err400 = urllib.error.HTTPError("http://x", 400, "Bad Request", {}, io.BytesIO(b"{}"))
        with um.patch("urllib.request.urlopen", side_effect=[err400, _FakeResp({"choices": [{"message": {"content": "FREE_OK"}}]})]):
            r_or = bte.invoke_model({"id": "e1", "backend": "or_free", "api_model": "baidu/ernie:free"}, "high", "prompt")
            assert r_or["ok"] and r_or["text"] == "FREE_OK"

        # 6) Codex CLI подписочная ветка с восстановлением env LLM_ASK_CODEX_EFFORT.
        import llm_ask as _llm_ask
        with um.patch.object(_llm_ask, "rail_codex", return_value=("CODEX_OK", "")) as mk:
            r_cdx = bte.invoke_model({"id": "cx", "backend": "codex", "api_model": "gpt-6.1-terra"}, "xhigh", "prompt")
            assert r_cdx["ok"] and r_cdx["text"] == "CODEX_OK" and mk.call_count == 1
        assert "LLM_ASK_CODEX_EFFORT" not in os.environ or os.environ["LLM_ASK_CODEX_EFFORT"] != "xhigh"

        # 6) Сетевая ошибка -> ok=False и непустой err (мёртвая модель не считается живой).
        with um.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            r_err = bte.invoke_model({"id": "g6", "backend": "openai", "api_model": "gpt-6.2-sol"}, "low", "prompt")
            assert not r_err["ok"] and "down" in r_err["err"]


def test_aggregate_shards() -> None:
    """Проверяет корректный расчёт gate_acc, bug_recall_cited, med_sec, med_words и таблицы кворума во временном каталоге."""
    with tempfile.TemporaryDirectory() as tmpdir:
        shard_dir = os.path.join(tmpdir, "shards")
        os.makedirs(shard_dir)
        test_records = []
        for i, case in enumerate(bte.CASES):
            is_clean = case["kind"] == "clean"
            strict_hit = is_clean or case["id"] in {"B01", "B02"}
            cited_hit = is_clean or case["id"] in {"B01", "B02", "B03"}
            test_records.append({
                "model": "test-model",
                "family": "test-family",
                "backend": "test-backend",
                "effort": "low",
                "case_id": case["id"],
                "case_kind": case["kind"],
                "canary": f"CTX-{case['id']}",
                "ok": True,
                "sec": 1.0 + i * 0.1,
                "words": 10 + i,
                "context_ok": True,
                "correct_strict": strict_hit,
                "correct_cited": cited_hit,
                "correct_any": cited_hit,
                "verdict": "OK" if is_clean else "NOT_OK",
                "proven_bad": case["id"] in {"B01", "B02"},
                "reply": f"Test reply for {case['id']}",
            })
        with open(os.path.join(shard_dir, "test-model.json"), "w", encoding="utf-8") as f:
            json.dump(test_records, f, ensure_ascii=False)

        results_path = os.path.join(tmpdir, "results.json")
        summary_path = os.path.join(tmpdir, "summary_table.md")
        payload = bte.aggregate_shards(shard_dir=shard_dir, results_path=results_path, summary_md_path=summary_path)
        assert len(payload["cells"]) == 1
        cell = payload["cells"][0]
        assert cell["n"] == 10
        assert cell["gate_acc"] == 7
        assert cell["gate_acc_cited"] == 8
        assert cell["med_sec"] == round(statistics.median([1.0 + i * 0.1 for i in range(10)]), 1)
        assert cell["med_words"] == int(statistics.median([10 + i for i in range(10)]))
        assert "ALL" in payload["panel_simulation"] and "v2.1" in open(summary_path, encoding="utf-8").read()
        assert os.path.isfile(results_path) and os.path.isfile(summary_path)


def main() -> int:
    """Запускает все unit-тесты и возвращает 0 при успехе или 1 при падении."""
    tests = [
        test_cases_structure,
        test_no_bug_hints_in_cases,
        test_clean_cases_execute,
        test_build_prompt,
        test_score_response,
        test_simulate_panels,
        test_invoke_model_mocked,
        test_aggregate_shards,
    ]
    failed = []
    for t in tests:
        try:
            t()
            print(f"OK   {t.__name__}")
        except Exception as exc:
            print(f"FAIL {t.__name__}: {exc}")
            failed.append(t.__name__)
    if failed:
        print(f"Failed ({len(failed)}): {', '.join(failed)}")
        return 1
    print(f"All {len(tests)} tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
