# Prompt crutches vs goal-and-done prompt: 1,000 refund tickets, 7 models

Raw data and code behind the longread
[We Removed the "Be Extra Careful" Crutches From Our Prompts](../../longreads/prompt-crutches-1000-tickets-7-models-2026-12-15.md)
([RU](../../longreads-ru/prompt-crutches-1000-tickets-7-models-2026-12-15.md)).

| File | What it is |
|---|---|
| `gen.py` | Generates the 1,000 synthetic refund tickets and the policy (seed 1215); gold answers are computed by code. |
| `run.py` | Runs one model on N tickets for arms A (crutches), B (goal + done criterion) and C (A without "write out your reasoning"). The three arm prompts are at the top of the file. |
| `report.py` | Builds `report.txt` from `out/*.jsonl`: accuracy, mean answer length, exact paired sign test. |
| `report.txt` | The table used in the article. Re-running `python report.py` in this folder reproduces it. |
| `out/<model>.jsonl` | One line per answer: ticket id, ticket class, arm, graded ok, answer length, seconds, the last 160 characters of the answer. |
| `_test_run.py` | Tests for the parser and grader. |

`run.py` imports a small `rails` module from our private harness that only wraps the vendor CLIs (Claude Code, Codex, GLM) with a clean environment; it is not published because it carries local paths. To rerun, replace `rails.call(rail, system, user)` with your own client that returns `(answer_text, seconds)`.

Known limits are listed in the article: synthetic tickets without tools, answer length as a cost proxy, a data defect in the `big` class (90 tickets), up to 3 grades kept from before a one-cent grader fix, and arm A declined on Claude.
