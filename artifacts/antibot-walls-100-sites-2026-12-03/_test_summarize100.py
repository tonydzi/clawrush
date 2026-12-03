# Machine: MacStudioM4 · Agent: Codex (тест написан чужой моделью по контуру сборки, S87974) · 2026-12-03
import json

import pytest

import summarize100


@pytest.fixture
def summary(tmp_path, monkeypatch):
    monkeypatch.setattr(summarize100, "HERE", tmp_path)

    sites = [
        {"name": "errors", "cat": "news"},
        {"name": "majority", "cat": "news"},
        {"name": "mixed", "cat": "shop"},
        {"name": "one_failed", "cat": "shop"},
    ]
    (tmp_path / "sites100.json").write_text(json.dumps(sites), encoding="utf-8")

    verdicts = {
        "camoufox": {
            "errors": ["OK", "ERROR", "ERROR"],
            "majority": ["OK", "OK", "WALL"],
            "mixed": ["OK", "WALL", "BLOCKED"],
            "one_failed": ["OK", "OK", "OK"],
        },
        "patchright-chrome-hl": {
            "errors": ["OK", "WALL", "WALL"],
            "majority": ["OK", "WALL", "WALL"],
            "mixed": ["OK", "WALL", "BLOCKED"],
            "one_failed": ["OK", "OK", "OK"],
        },
    }

    for engine, site_verdicts in verdicts.items():
        rows = []
        if engine == "camoufox":
            rows.append({"rep": 0, "site": "majority", "verdict": "ERROR"})
        for site, values in site_verdicts.items():
            for rep, verdict in enumerate(values):
                rows.append({"rep": rep, "site": site, "verdict": verdict})
        (tmp_path / (engine + ".jsonl")).write_text(
            "".join(json.dumps(row) + "\n" for row in rows),
            encoding="utf-8",
        )

    summarize100.main()
    return json.loads((tmp_path / "summary100.json").read_text(encoding="utf-8"))


def test_errors_are_not_successes(summary):
    """Guard against treating ERROR as a successful visit."""
    assert summary["per_site"]["errors"]["camoufox"] == ["OK", "ERROR", "ERROR"]
    assert summary["engines"]["camoufox"]["sites_passed"] == 2


def test_majority_requires_two_ok_visits(summary):
    """Guard against accepting a site without an OK majority."""
    assert summary["per_site"]["majority"]["camoufox"] == ["OK", "OK", "WALL"]
    assert summary["per_site"]["mixed"]["camoufox"] == ["OK", "WALL", "BLOCKED"]
    assert summary["engines"]["camoufox"]["sites_passed"] == 2
    assert summary["both_stealth_fail"] == ["errors", "mixed"]


def test_both_stealth_fail_requires_both_engines(summary):
    """Guard against including sites where only one stealth engine failed."""
    assert summary["both_stealth_fail"] == ["errors", "mixed"]
    assert "majority" not in summary["both_stealth_fail"]
    assert "one_failed" not in summary["both_stealth_fail"]


def test_error_counts_are_separate_from_ok(summary):
    """Guard against counting ERROR rows as OK."""
    counts = summary["engines"]["camoufox"]["counts"]
    assert counts["ERROR"] == 2
    assert counts["OK"] == 7


def test_last_duplicate_row_wins(summary):
    """Guard against retaining an older duplicate visit."""
    assert summary["per_site"]["majority"]["camoufox"] == ["OK", "OK", "WALL"]
    assert summary["engines"]["camoufox"]["visits"] == 12
    assert summary["engines"]["camoufox"]["counts"]["ERROR"] == 2


def test_incomplete_run_single_ok_is_not_a_pass():
    """Guard against an interrupted run where one OK load (1/1) counted as a passed site."""
    assert summarize100.site_passed(["OK"]) is False
    assert summarize100.site_passed(["OK", "OK"]) is True
    assert summarize100.site_passed(["OK", "OK", "WALL"]) is True
    assert summarize100.site_passed(["OK", "WALL", "BLOCKED"]) is False
    assert summarize100.site_passed(["OK", "ERROR"]) is False


def test_two_ok_out_of_four_is_not_a_pass():
    """Guard against counting 2 OK of 4 loads (no majority) as a passed site."""
    assert summarize100.site_passed(["OK", "OK", "BLOCKED", "BLOCKED"]) is False
    assert summarize100.site_passed(["OK", "OK", "OK", "BLOCKED"]) is True
    assert summarize100.site_passed(["OK", "OK", "WALL"]) is True
    assert summarize100.site_passed(["OK", "OK"]) is True
    assert summarize100.site_passed(["OK"]) is False
