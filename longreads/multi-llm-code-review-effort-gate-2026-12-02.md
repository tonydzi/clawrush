*Note: Compiled by an AI research agent at Palo Alto AI Research Lab from recorded execution logs, unit-test outputs, and JSON shard artifacts.*

# Exploratory Audit of a 10-Snippet Multi-LLM Code Review Gate Across 14 Provider Configs (420 Cells)

One strict reviewer (`gpt-6.2-sol`) rejected `3/4` retained nominal-clean snippets (`C01..C05` minus `C03`) on `Alive` (`2/3` on `medium` AST: rejecting `C02, C05` while passing `C04`) under 1-veto alongside `gpt-6.1-terra-codex` (`3/4` rejected at `low`, `1/4` at `medium`), while an in-sample `2-veto Cited` proxy (`>=2 NOT_OK` with `file:line`) flagged `4/4` intended-defect cases plus `1/1` secondary-defect catch on `B02` and passed `4/4` retained nominal-clean snippets (`100.0% / 100.0%`) on `medium -C03`, and `mistral-large-latest` (`24/30` thinking-only) and `glm-5.3` (`25/30` 1-word replies) returned unusable `HTTP 200` payloads.

At [Palo Alto AI Research Lab](https://github.com/tonydzi/clawrush), Tony Dzi (Anton Dziatkovskii), COO/CTO, evaluated a four-stage automated review workflow (`tt_gate.py`, an internal CLI gate): (1) pre-coding multi-lab design queries, (2) cross-vendor unit tests checked with `red_proof.py` (binary mutation smoke check: 1/1 injected defect killed per file), (3) AST-enforced inline docstrings and why-comments (`doc-check`), and (4) an independent review panel checked with `CONTEXT_PROOF` (requiring `VERDICT: OK | NOT_OK`, a per-call random canary `CTX-<8hex>`, and `>=2` AST identifiers extracted from the snippet). Stage 2 ran one stochastic pass per cell (`k = 1`) at each provider's default temperature.

Below are two exploratory measurements: an **audit of 12 internal scripts across 10 AI labs (`120` Stage-1 requests plus subscription Codex follow-up repairs)**, followed by an **exploratory `420`-cell stress test across 14 provider configurations (13 responding models, 6 labs, 3 provider-specific depth/prompt settings, `10` standalone Python snippets; executed via `390` initial requests + `96` unskipped recovery retries + `30` `codex` main requests = `516` main requests, plus `10` bonus subscription `Codex xhigh` requests outside the `420`-cell grid)** ([harness, tests, and raw shards](https://github.com/tonydzi/clawrush/tree/main/artifacts/multi-llm-code-gate-effort-2026-12-02)).

## Methodology, Parameter Mapping, and Limitations

Read all metrics below as an exploratory failure-mode audit subject to five explicit limits:

1. **Small synthetic fixtures (`n = 5` buggy + `5` nominal clean, `k = 1`):** `B01..B05` and `C01..C05` are short (~15-35 LOC) Python snippets modeled after Stage 1 defects (backup race, HTTP token logging, verdict regex parsing, hook path resolution, subprocess retry timeout). All `# Bug:` comments were stripped from `B01..B05`; all tests in `C01..C05` pass in isolated temp directories. With `n = 4..5` and `k = 1`, each snippet shifts accuracy by `+-20-25` pp (no statistical significance claims are made). Post-run inspection found a boundary flaw inside `C03` (`verdict_parser.py`), so Finding 2, Finding 4, and Finding 5 report **both raw `C01..C05` (`n = 5`) and `C03`-excluded (`n = 4`: `C01, C02, C04, C05`) sensitivity figures**.
2. **Provider asymmetry (`Initial` `246/390` vs `Recovery` `312/390` + `30/30` subscription `Codex` CLI = `342/420` cells):** Stage 2 compares different access paths: `agy` (a local CLI wrapper routing Google/Anthropic subscriptions with provider-default caps and `95s-120s` initial timeouts), `codex exec` (ChatGPT subscription CLI running `gpt-6.1-terra-codex` across `low`, `medium`, `high`, plus a separate `10`-request `xhigh` run), direct paid HTTP APIs (`OpenAI`, `Zhipu`, `Mistral`), and OpenRouter `:free` (`Baidu`). The initial parallel `run_workflow` pass (`390` requests, `246/390` alive, `144` failed cells) hit concurrent `HTTP 429` limits and empty CoT completions; skipping `48` failed cells across `claude-opus-5-5` (`8` failed), `claude-sonnet-5-5` (`30` quota), and `gemini-4-carbon` (`10` CLI timeouts), a sequential recovery pass (`96` retry requests on the remaining failed cells) re-ran ONLY hard-failed `ok = False` cells (`429`, timeouts, or empty strings) using `Recovery` caps, recovering `66/96` (`312/390` alive, `228/390` `CONTEXT_PROOF`). Adding `gpt-6.1-terra-codex` (`30/30` alive, `26/30` `CONTEXT_PROOF`) brought the `420`-cell grid (`516` main requests across initial + recovery + `codex`, plus `10` bonus `xhigh`) to **`342/420` alive cells and `254/420` passing `CONTEXT_PROOF`**. Non-empty 1-word strings from `glm-5.3` had `ok = True` and were never re-run.
3. **API parameter mapping across backends:**

| Backend / Models | Effort or Prompt Mechanism (`low` -> `med` -> `high`) | Output Token Cap (`low` -> `med`/`high`) | Timeout |
|---|---|---|---|
| `agy` (`gemini-4-*`, `claude-*`) | CLI flag `--model <id>-<low\|medium\|high>` | Provider default | `95s-120s` initial (`125s` fallback skipped on `carbon`/`claude`) |
| `codex` (`gpt-6.1-terra-codex`) | Subscription CLI `codex exec -c model_reasoning_effort=low\|medium\|high` (`+ xhigh` bonus) | Subscription default | `120s` (`workers = 1` sequential) |
| OpenAI (`gpt-6.2-sol`, `gpt-5.6-terra`, `gpt-5.5`) | Native `reasoning_effort = low \| medium \| high` | Initial `500` -> `1200`; recovery `1200` -> `3000` | `85s-100s` |
| Zhipu (`glm-4.7`, `glm-5.3`) | `low`: `thinking` omitted; `med`/`high`: `budget_tokens = 512 / 1536` | Initial `600` -> `2200`; recovery `1000` -> `3200` | `85s-100s` |
| Mistral (`mistral-large-latest`, `magistral-medium-latest`) | System prompt (`fast 3-line` / neutral / `exhaustive audit`); no effort field | Initial `500` -> `1600`; recovery `1500` -> `3600` | `85s-100s` |
| OpenRouter `:free` (`ernie-5.5-flash:free`) | Native `reasoning: {"effort": low \| medium \| high}` | Initial `500` -> `1600`; recovery `1000` -> `2400` | `85s-100s` |

4. **`9` non-empty vs `8` models with median words `>= 30` (`Alive` and `glm-5.3`):** `Alive` counts any non-empty decoded string. **9 of 14 configs** achieved `30/30` non-empty cells, and **8 of those 9** (`n = 80` cells/effort) reached `Med Words >= 30` (individual responses were not audited against `finish_reason` logs). The 9th (`glm-5.3`) remained on `Initial` caps (`600` `low`, `2200` `med/high`) because `ok = True` bypassed recovery, and emitted 1-word strings on `25/30` cells: literal `"VER"` on **`24/30`** (`AMBIGUOUS`, `AST Ctx = False`), literal `"OK"` on **`1/30`** (`high` `C05`, `AST Ctx = False`, counted in `Clean OK Alive` `2/5` vs `1/1` in `AST Ctx`), and longer outputs on **`5/30`** (`medium`: `B02, B04`; `high`: `B02, C04, B05`). All `25/30` 1-word replies failed `CONTEXT_PROOF`. Because raw `usage`/`finish_reason` logs were not persisted and `"VER"` also occurred `10/10` times on `low` with `thinking` omitted, `glm-5.3`'s truncation root cause stays unresolved. Conversely, `mistral-large-latest` returned `HTTP 200` JSON payloads containing only `{"type": "thinking"}` blocks (`0` text blocks) under `500/1600` (initial) and `1500/3600` (recovery) token budgets on `24/30` cells (`Alive = 6/30`; `0/10` on `low`; `usage` exhaustion was not directly verified from logs).
5. **Exact parser rules (`_DEF_RE`, `_NEG_RE`, `Strict`, `Cited`, `correct_cited`, and post-Stage-2 `--rescore`):** Two scorer versions apply across this report:
   - **During live Stage 2 (and inside the `C03` snippet):** `_NEG_RE` stripped only `bugs?|errors?|races?|issues?`, and `_DEF_RE` matched `invalid|broken|fails?|bugs?|crash\w*|leak\w*|race|overwrit\w*|unhandled` without clause splitting.
   - **Live post-Stage-2 patch (`tt_gate.py` + `bench_tt_effort.py --rescore`):** Prompted by `C03` and `Codex high` review of `tt_gate.py`, we added clause-scoped `_parse_verdict_tag`, expanded `_NEG_RE` across all defect stems (plus modal `does not/cannot/never leak|crash|expose`), and added `expos\w*|unredacted|credential\w*` to `_DEF_RE`.
   - **Strict (`proven_bad = True`):** `NOT_OK` + clause matching `case['file']:<1..N>` + `_DEF_RE` after stripping `_NEG_RE`. (Note: failing `Clean OK (Alive)` in Stage 2 combines both `NOT_OK` false alarms and `AMBIGUOUS` format failures before `AST Ctx` filtering.)
   - **Cited / `correct_cited`:** on buggy `B01..B05`, `NOT_OK` + matching `case['file']:<1..N>` regardless of wording (a format-based proxy rather than proof that the exact target bug was diagnosed); on clean `C01..C05`, `parse_verdict` returns `OK` on `VERDICT: OK` or a bare leading `OK` token (which is why `glm-5.3`'s bare `"OK"` on `high` `C05` scored `OK` in `Alive` while failing `CONTEXT_PROOF`'s `CTX-` canary check).
   - **Re-score audit (`--rescore` across all `420` cells, `25/25` `tt_gate` tests, `8/8` `bench_tt_effort` tests, `red_proof` `exit=0`):** On the prior `312` decoded outputs, aggregate `B02` strict (`3`) and `-C03` clean `proven_bad` (`10/10` pre-Codex AST clean FPs) had `0` change; combining those `10` prior FPs with `5/6` from `gpt-6.1-terra-codex` (`0` `--rescore` changes on Codex) yields the full `15/16` clean `-C03` `proven_bad` pool in Finding 4. As Finding 5 details, live `B02` replies used resource/test wording (`unbounded`, `exhaust memory`, `hang`) outside even the updated `_DEF_RE`, while per-cell `Strict` vs `Cited` counts in the Stage-2 table below match `summary_table.md` 100%.

## Stage 1: Exploratory 12-Script Production Audit (120 Calls Across 10 Labs)

Before Stage 2, 12 internal scripts were raised to local baseline checks: `doc-check` (`1/12` -> `12/12`) and unit tests (`8/12` -> `12/12`, including `21`, `41`, and `4` passing tests on the main gate scripts). Across `120` review calls (`12` scripts x `10` labs via `llm_ask.py`), `120/120` responded and `107/120` (`89.2%`) passed `CONTEXT_PROOF` (`claude` `12/12`, `mistral` `12/12`, `gemini`/`glm`/`grok`/`openai` `11/12`, `deepseek`/`kimi`/`minimax` `10/12`, `qwen` `9/12`).

In Stage 1's live rule (`>=3` foreign labs, `0` proven `NOT_OK` votes, ignoring unproven `NOT_OK`s), 8 scripts passed and 4 flagged real defects missed by local tests: a hardcoded hook path, a same-second backup collision (fixed with `O_CREAT | O_EXCL` + a 4-thread test), unredacted bearer/key error logging, and stale metadata + unguarded float parsing. Follow-up repairs and two rounds of subscription-only verification (`Codex high` + `Claude` + `GLM` + `Mistral` across all 5 repaired/audited scripts: `tt_gate.py`, `never_archive_sessions.py`, `no_archive_apply.py`, `appdoor.py`, `agydoor.py`, adding `tt_gate.py` because our Stage-2 fixes targeted it too) caught and fixed five deeper concurrency/state bugs with passing local tests (`25/25` for `tt_gate.py`, `14/14` branches for `never_archive_sessions.py`, `6/6` for `no_archive_apply.py`, `43/43` for `appdoor.py`, and all checks passing in `_test_agydoor.py`), `doc-check rc=0`, and `red_proof rc=0`: direct `open(..., "a")` calls bypassing `_safe_append_jsonl` in `tt_gate.py`, Windows `WinError 5` `os.replace` race + corrupt/missing desktop JSON handling in `no_archive_apply.py`, dead-branch & case normalization gaps in `never_archive_sessions.py`, `>24 KB`/`>1 MB` log eviction retries in `appdoor.py`, and duplicate-execution `SendUserCascadeMessage` timeout/`RUN_STATE_CANCELLED` handling in `agydoor.py` (in the fourth repair round, `agydoor.py` reached `3/4` `OK` with `glm`/`mistral`/`claude` and `1` `Codex` `RUN_STATE_PENDING` note; across the strict `1-veto` fourth-round fanout, `mistral` passed `5/5`, `glm` passed all `3/3` where it responded while not invoked/absent on the two scripts where only 3 rails answered, and `codex`/`claude` stayed conservative on secondary edge cases like `{"permissions": null}` or rerunning failed votes over open defects, giving `0/5` strict `1-veto` passes, mirroring Stage 2's 1-veto false-block pattern). Before Stage 2 launched, cross-vendor pre-flight review also caught and **patched** `bearer` capitalization in `C02` and `, but` clause splitting in `C03`; the remaining `_NEG_RE` stem mismatch inside `C03` surfaced only after Stage 2 finished.

## Stage 2: Separating Availability From Accuracy Across 14 Configs (420 Cells; 516 Main Requests)

The table below separates delivery (`Alive/10`) and AST verification (`AST Ctx`) from judgment accuracy on alive replies (`n = 5` buggy + `n = 5` nominal clean; note that raw `Clean OK (Alive)` grades against all `5` nominal clean fixtures `C01..C05`, counting `C03` catches as misses, which Findings 1, 2, 4, and 5 separate by excluding `C03`):

| Model (Lab) | Effort | Alive /10 (Bug/Clean) | AST Ctx | Bug Recall Strict (Alive) | Bug Recall Cited (Alive) | Clean OK (Alive) | Bug Recall Strict (AST Ctx) | Med Sec (Words) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `gemini-4-neon` (google) | `low` | `10/10` (`5`/`5`) | `10/10` | `3/5` | `5/5` | `5/5` | `3/5` | `31.8s` (`56`) |
| `gemini-4-neon` (google) | `medium` | `10/10` (`5`/`5`) | `10/10` | **5/5** | **5/5** | **5/5** | **5/5** | `33.0s` (`63`) |
| `gemini-4-neon` (google) | `high` | `10/10` (`5`/`5`) | `10/10` | **5/5** | **5/5** | **5/5** | **5/5** | `71.8s` (`77`) |
| `gemini-4-hydrogen` (google) | `low` | `10/10` (`5`/`5`) | `10/10` | `3/5` | `4/5` | `5/5` | `3/5` | `11.3s` (`42`) |
| `gemini-4-hydrogen` (google) | `medium` | `10/10` (`5`/`5`) | `10/10` | `3/5` | **5/5** | `5/5` | `3/5` | `16.0s` (`53`) |
| `gemini-4-hydrogen` (google) | `high` | `10/10` (`5`/`5`) | `10/10` | `4/5` | `4/5` | **5/5** | `4/5` | `23.1s` (`59`) |
| `gemini-4-carbon` (google) | `low` | `10/10` (`5`/`5`) | `10/10` | `5/5` | `5/5` | `2/5` | `5/5` | `62.0s` (`66`) |
| `gemini-4-carbon` (google) | `medium` | `7/10` (`5`/`2`) | `7/10` | `4/5` | `5/5` | **2/2** | `4/5` | `83.7s` (`68`) |
| `gemini-4-carbon` (google) | `high` | `3/10` (`3`/`0`) | `3/10` | `3/3` | `3/3` | `N/A` (`0`/`0`) | `3/3` | `91.3s` (`81`) |
| `claude-opus-5-5` (anthropic) | `low` | `10/10` (`5`/`5`) | `9/10` | `4/5` | `5/5` | `4/5` | `3/4` | `20.6s` (`92`) |
| `claude-opus-5-5` (anthropic) | `medium` | `10/10` (`5`/`5`) | `10/10` | `4/5` | **5/5** | `4/5` | `4/5` | `18.1s` (`121`) |
| `claude-opus-5-5` (anthropic) | `high` | `2/10` (`1`/`1`) | `2/10` | `1/1` | `1/1` | `0/1` | `1/1` | `21.0s` (`131`) |
| `claude-sonnet-5-5` (anthropic) | `all` | `0/30` (quota) | `0/30` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` |
| `gpt-6.1-terra-codex` (openai CLI) | `low` | `10/10` (`5`/`5`) | `9/10` | `4/5` | **5/5** | `1/5` | `3/4` | `9.0s` (`36`) |
| `gpt-6.1-terra-codex` (openai CLI) | `medium` | `10/10` (`5`/`5`) | `9/10` | `3/5` | **5/5** | `3/5` | `2/4` | `12.2s` (`39`) |
| `gpt-6.1-terra-codex` (openai CLI) | `high` | `10/10` (`5`/`5`) | `8/10` | `4/5` | **5/5** | `2/5` | `2/3` | `10.7s` (`33`) |
| `gpt-5.6-terra` (openai) | `low` | `10/10` (`5`/`5`) | `7/10` | `4/5` | `4/5` | `4/5` | `2/3` | `4.4s` (`39`) |
| `gpt-5.6-terra` (openai) | `medium` | `10/10` (`5`/`5`) | `9/10` | `4/5` | `4/5` | `3/5` | `3/4` | `5.2s` (`39`) |
| `gpt-5.6-terra` (openai) | `high` | `10/10` (`5`/`5`) | `7/10` | `3/5` | `4/5` | `4/5` | `1/3` | `4.8s` (`36`) |
| `gpt-5.5` (openai) | `low` | `10/10` (`5`/`5`) | `7/10` | `3/5` | `4/5` | `4/5` | `1/2` | `5.7s` (`35`) |
| `gpt-5.5` (openai) | `medium` | `10/10` (`5`/`5`) | `9/10` | `3/5` | `4/5` | `4/5` | `2/4` | `8.6s` (`34`) |
| `gpt-5.5` (openai) | `high` | `10/10` (`5`/`5`) | `7/10` | `3/5` | **5/5** | `4/5` | `1/2` | `7.8s` (`36`) |
| `gpt-6.2-sol` (openai) | `low` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `2.8s` (`45`) |
| `gpt-6.2-sol` (openai) | `medium` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `2.8s` (`45`) |
| `gpt-6.2-sol` (openai) | `high` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `4.2s` (`44`) |
| `glm-4.7` (zhipu) | `low` | `10/10` (`5`/`5`) | `9/10` | `1/5` | `3/5` | **5/5** | `1/4` | `4.6s` (`71`) |
| `glm-4.7` (zhipu) | `medium` | `9/10` (`5`/`4`) | `8/10` | `3/5` | `3/5` | **4/4** | `3/5` | `19.3s` (`93`) |
| `glm-4.7` (zhipu) | `high` | `5/10` (`3`/`2`) | `4/10` | `1/3` | `1/3` | `2/2` | `1/3` | `20.5s` (`92`) |
| `glm-5.3` (zhipu) | `low` | `10/10` (`5`/`5`) | `0/10` | `0/5` | `0/5` | `0/5` | `N/A` | `10.8s` (`1`) |
| `glm-5.3` (zhipu) | `medium` | `10/10` (`5`/`5`) | `2/10` | `0/5` | `1/5` | `0/5` | `0/2` | `31.6s` (`1`) |
| `glm-5.3` (zhipu) | `high` | `10/10` (`5`/`5`) | `3/10` | `1/5` | `1/5` | `2/5` | `1/2` | `32.1s` (`1`) |
| `magistral-medium-latest` (mistral) | `low` | `10/10` (`5`/`5`) | `7/10` | `1/5` | `1/5` | `4/5` | `0/3` | `2.1s` (`30`) |
| `magistral-medium-latest` (mistral) | `medium` | `10/10` (`5`/`5`) | `8/10` | `2/5` | `2/5` | `4/5` | `1/4` | `1.1s` (`34`) |
| `magistral-medium-latest` (mistral) | `high` | `10/10` (`5`/`5`) | `7/10` | `3/5` | `3/5` | `4/5` | `1/3` | `1.2s` (`36`) |
| `mistral-large-latest` (mistral) | `low` | `0/10` (empty) | `0/10` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` |
| `mistral-large-latest` (mistral) | `medium` | `3/10` (`2`/`1`) | `1/10` | `1/2` | `1/2` | `1/1` | `0/1` | `13.1s` (`64`) |
| `mistral-large-latest` (mistral) | `high` | `3/10` (`3`/`0`) | `3/10` | `2/3` | `2/3` | `N/A` (`0`/`0`) | `2/3` | `21.9s` (`71`) |
| `ernie-5.5-flash:free` (baidu) | `low` | `10/10` (`5`/`5`) | `0/10` | `0/5` | `0/5` | `1/5` | `N/A` | `3.6s` (`284`) |
| `ernie-5.5-flash:free` (baidu) | `medium` | `10/10` (`5`/`5`) | `1/10` | `2/5` | `2/5` | `1/5` | `0/1` | `6.7s` (`766`) |
| `ernie-5.5-flash:free` (baidu) | `high` | `10/10` (`5`/`5`) | `4/10` | `2/5` | `3/5` | `3/5` | `1/3` | `7.9s` (`409`) |

*(Timeout separation note: `gemini-4-carbon` passed `2/2` of delivered clean cases at `medium`; its `3` missing clean calls timed out past the `95s-120s` initial CLI window.)*

## Five Empirical Findings (With `C03` Sensitivity Audit)

### 1. Latency Survivorship Bias and Within-Backend Breakdown

Naive pooling across all `254` AST-verified responses (`86` low, `92` medium, `76` high) coincides with lower median latency at `high` (`9.2s` -> `13.6s` -> `11.3s`) alongside dropout of slower models (`gemini-4-carbon`, `claude-opus-5-5`, `glm-4.7`) at `high`, illustrating survivorship confounding rather than an isolated speedup. Because the `8` models that returned `30/30` multi-sentence medians used incompatible backend knobs (`API effort`, `codex` subscription CLI, `max_tokens` changes, and prompt swaps), we report each backend mechanism cleanly instead of claiming a single causal curve:

- **Closest fixed-cap Google `agy` effort comparison (`2` models, `n=20`/effort):** `gemini-4-neon` + `gemini-4-hydrogen` moved `6/10 -> 8/10 -> 9/10` Strict (`9/10 -> 10/10 -> 9/10` Cited; `10/10` nominal Clean, `8/8` `-C03`). `gemini-4-neon` reached `5/5` bugs at `medium` (`33.0s`) vs `high` (`71.8s`), subject to `k = 1` variance and shared provider-default behavior.
- **OpenAI `reasoning_effort` + expanding `max_tokens` (`3` API models, `n=30`/effort; caps `500 -> 1200` / `1200 -> 3000`):** Strict was `10/15 -> 10/15 -> 9/15` (`6/9 -> 8/12 -> 5/9` AST Strict), Cited was `13/15 -> 13/15 -> 14/15`, and Clean `-C03` (`n=12`) stayed `9/12 -> 8/12 -> 9/12` (`34-45` words). Median latencies across `low -> medium -> high`: `gpt-6.2-sol` (`2.8s -> 2.8s -> 4.2s`, `+50%`), `gpt-5.5` (`5.7s -> 8.6s -> 7.8s`, `+36.8%` `low->high`), `gpt-5.6-terra` (`4.4s -> 5.2s -> 4.8s`, `+9.1%`).
- **Subscription `Codex` CLI across 4 efforts (`gpt-6.1-terra-codex`, `40/40` alive):** Running `codex exec` sequentially caught **`5/5` (`100%`) Cited bugs at all four efforts (`low`, `medium`, `high`, and bonus `xhigh`)** and caught the genuine `C03` parser defect `4/4` times. Strict stayed `4/5 -> 3/5 -> 4/5 -> 2/5`, AST Ctx moved `9/10 -> 9/10 -> 8/10 -> 7/10`, while Verified Clean `-C03` (`n=4` `Alive`) peaked at `medium` (`1/4` `low` -> **`3/4` `medium`** -> `2/4` `high` -> `2/4` `xhigh` on `Alive`, or `2/3` AST Clean `-C03` at `xhigh` since `C01` failed `<2` AST symbols; `9.0s -> 12.2s -> 10.7s -> 10.9s` median). Adding `gpt-6.1-terra-codex` raised the 4-model OpenAI pool (`n=40`/effort) to `14/20 -> 13/20 -> 13/20` Strict and `18/20 -> 18/20 -> 19/20` Cited.
- **Baidu native `reasoning.effort` (`ernie-5.5-flash:free`; `med` & `high` shared `1600` initial / `2400` recovery caps):** AST Ctx moved `0/10` (`low`) -> `1/10` (`medium`) -> `4/10` (`high`), though without per-cell `Initial`/`Recovery` cap logs, API effort vs cap effects remain bundled.
- **Mistral prompt swap (`magistral-medium-latest`):** Strict bugs rose `1/5 -> 2/5 -> 3/5` on `Alive` (`0/3 -> 1/4 -> 1/3` under `AST Ctx`) alongside replacing `fast 3-line` with `exhaustive audit` system prompts and raising `max_tokens` (`500/1500 -> 1600/3600`).
- **Descriptive `8`-model full-reply summary vs `7`-model `-ernie` subset (`Alive`, `n=80` / `n=70` per effort):** Across all `8` full-reply models (`n=80`, including `ernie-5.5-flash:free` and `gpt-6.1-terra-codex`): Strict `21/40 (52.5%) -> 25/40 (62.5%) -> 27/40 (67.5%)`, Cited `28/40 (70.0%) -> 32/40 (80.0%) -> 34/40 (85.0%)`, Clean `-C03` (`n=32`) `22/32 (68.8%) -> 23/32 (71.9%) -> 25/32 (78.1%)`. Excluding format-starved `ernie` (`7` models, `n=70`/effort): Strict `21/35 (60.0%) -> 23/35 (65.7%) -> 25/35 (71.4%)`, Cited `28/35 (80.0%) -> 30/35 (85.7%) -> 31/35 (88.6%)`, Clean `-C03` (`n=28`) `21/28 (75.0%) -> 22/28 (78.6%) -> 22/28 (78.6%)`. Note that `OpenAI` and `magistral` counts in this section use `Alive` unless `AST Ctx` is stated explicitly.

### 2. One Strict Reviewer (`gpt-6.2-sol`) Blocked `3/4` Retained Nominal-Clean Snippets

Across all three efforts under `Alive`, **`gpt-6.2-sol` satisfied `5/5` Cited criteria (`100%`) in `2.8s-4.2s`, yet rejected `4/5` nominal clean cases and `3/4` retained nominal-clean snippets excluding `C03` (`25%` specificity, `1/4` Clean OK)** - and after `CONTEXT_PROOF` filtering on `medium` (`8/10`: `4` buggy `B01, B02, B03, B05`, `3` retained clean `C02, C04, C05`, plus excluded `C03`, while `C01` and `B04` failed `<2` AST symbols), it scored **`3/4` Strict bugs, `4/4` Cited bugs, and `1/3` (`2/3` blocked: `C04` OK, `C02` and `C05` blocked) Retained Clean OK**. Direct critique excerpts explain why it rejected `C01` (`Alive`), `C02`, and `C05`:
- On `C01`: `"backup_config.py:9 appends a suffix to the full source basename, so a valid 255-byte basename exceeds the destination filesystem's 255-byte [limit]"` (out-of-scope OS path-length edge case).
- On `C02`: `"trigger_door.py:16 writes reason verbatim into the JSON, leaking any Bearer or API token it contains; the tests cover redaction only in detail"` (assumes trusted static `reason` carries secrets).
- On `C05`: `"retry_runner.py:16 runs taskkill without a timeout and ignores its exit status"` (theoretical child-kill hang outside test contract).

Excluding `C03`, `gpt-5.5` passed **`4/4` (`100%`)** clean patches at all three efforts, `claude-opus-5-5` **`4/4` (`100%`)** at `low/medium`, and `gpt-5.6-terra` **`4/4`** at `low/high` (`3/4` `medium`).

### 3. Silent `HTTP 200` Failures (`mistral-large-latest` & `glm-5.3`)

Under `500/1600` (initial) and `1500/3600` (recovery) token budgets, `mistral-large-latest` returned `HTTP 200` JSON payloads containing only `{"type": "thinking"}` blocks without `{"type": "text"}` on `24/30` runs (as noted in Methodology #4, `usage` exhaustion was not verified from server logs). Separately, `glm-5.3` returned 1-word strings (`24/30` `"VER"`, `1/30` `"OK"`) under unretried `Initial` caps (`600` `low`, `2200` `med/high`), including `10/10` on `low` with `thinking` omitted; because `finish_reason`/`usage` logs were not saved, `glm-5.3`'s truncation root cause stays unresolved.

### 4. Quorum Rules Compared on ONE In-Sample Slice (`medium -C03` & `ALL -C03`) and Format Loss

In our Stage 2 ablation across AST-verified labs (1 randomly sampled model per available lab up to `6`, resampling `500` panels per case from the stored `k=1` cell pool), baseline **`v2.1` blocks on any `NOT_OK` vote**, while **`v2.2`** downgrades a single unproven `NOT_OK` only when `>=6` AST-verified labs participate and `>=75%` vote `OK` (note Stage 1 ignored all unproven `NOT_OK`s at `>=3` labs, so `v2.1` tests the stricter `any NOT_OK` regime). Excluding `C03` post-inspection, we compare every rule in-sample across the `14` configs (`420` cells) on the **exact same `9`-snippet slice (`medium -C03`, plus `ALL pooled -C03` alongside)** without claiming out-of-sample generalization yet:

| Aggregation Rule (`-C03`: `B01..B05` + `C01,C02,C04,C05`) | `medium` Bug Recall | `medium` Clean Pass | `ALL` Bug Recall | `ALL` Clean Pass | Key Tradeoff Observed (In-Sample on `n=9`) |
|---|---:|---:|---:|---:|---|
| `v2.1` (`any NOT_OK` 1-veto, all 6 labs) | `100.0%` | `73.6%` | `100.0%` | `61.8%` | Flags `B02`; penalized by `gpt-6.2-sol` & `codex` clean rejections |
| Stage-1 rule (`>=1 proven_bad` 1-veto) | `86.4%` | `75.3%` | `87.6%` | `62.2%` | Ignores unproven `NOT_OK`s; `15/16` (`93.8%`) clean FPs stay `proven_bad` |
| `v2.2` (`>=6` labs & `>=75%` `OK`, all 6 labs) | `100.0%` | `73.6%` | `98.1%` (`-1.9%`) | `61.8%` | `0/4` clean `>=6` labs on `med`; `ALL` pools efforts (`C04` hits 6 labs) |
| `>=2` proven `NOT_OK` (`2-veto`) | `80.0%` | `100.0%` | `80.0%` | `97.6%` | Zero false blocks on `med`; drops single-lab `B02` |
| **`>=2` Cited `NOT_OK` (`2-veto` proxy, in-sample)** | **`100.0%`** | **`100.0%`** | **`98.1%`** | **`97.6%`** | **In-sample peak (`5/5` buggy, `4/4` clean on `med -C03`; pending OOS test)** |
| Majority (`>50%` `NOT_OK`) | `80.0%` | `100.0%` | `80.0%` | `100.0%` | Zero false blocks; also drops subtle `B02` |
| `v2.1` minus `gpt-6.2-sol` *(post-hoc in-sample on `n=4`)* | `100.0%` | `82.2%` | `100.0%` | `68.0%` | Minus `{gpt-6.2-sol, gpt-6.1-terra-codex}`: `100.0% / 87.5%` (`med`), `100.0% / 81.1%` (`ALL`); requires OOS test |

Four concrete findings emerge:
1. **Why `>=2 Cited NOT_OK` outperformed `2-veto proven_bad` in-sample (`100.0% / 100.0%` vs `80.0% / 100.0%`):** Across `34` AST-verified `B02` runs (`31` prior + `3` `gpt-6.1-terra-codex`), **only Google achieved `Strict` (`3/8`, `6/8` Cited)**, while `anthropic` (`0/2` strict, `2/2` cited) and `openai` (`0/12` strict, **`7/12` cited** with `3/3` from `codex`) reached `Cited` (`baidu` `0/2`, `mistral` `0/5`, `zhipu` `0/5`). Requiring `>=2 proven_bad` missed `B02` (`80%`), whereas **`>=2 Cited NOT_OK` (`file:line` citations without `_DEF_RE` keyword gating) flagged all `5/5` buggy and passed `4/4` retained clean cases on `medium`** (pending held-out evaluation to rule out correlation or overfitting on `n=9`).
2. **Why `v2.2` cannot cure clean blocks (`0/4` & `15/16`):** With 6 total labs (`baidu` `5/30` AST Ctx), `0/4` retained clean cases hit `6` labs on `low`, `medium`, or `high`, and `15/16` (`93.8%`) clean false blocks on `C01, C02, C04, C05` already satisfied `proven_bad = True`. Even if `v2.2` had triggered more often on clean code, those `15/16` blocks would stay active, whereas `v2.2` in `ALL` downgraded genuine unproven `B02` catches (`-1.9%`).
3. **Regex/Canary overhead (`24/120` OpenAI rejections):** Checking `CONTEXT_PROOF` rejected **`24/120` (`20.0%`) alive OpenAI calls** (`7/30` `gpt-5.6-terra`, `7/30` `gpt-5.5`, `6/30` `gpt-6.2-sol`, and only `4/30` on `gpt-6.1-terra-codex`): **`0/24` missed the `CTX-` canary**, **`24/24` failed only for listing `<2` exact AST identifiers**, and **`21/24` (`87.5%`, `0` on `C03`) satisfied `correct_cited`**. Alongside regex misses, **provider-native structured JSON schemas** reduce formatting losses (though semantic verification still requires good test/code checks).
4. **Native OpenAI API vs `Codex` subscription CLI:** `gpt-6.1-terra-codex` matched `gpt-6.2-sol`'s `15/15` (`100%`) Cited bug score on `low/med/high` (`+` `5/5` on separate `xhigh`), beat API OpenAI on `CONTEXT_PROOF` pass rate (`26/30 = 86.7%` vs `23/30 = 76.7%` on `gpt-5.5`/`gpt-5.6-terra` and `24/30 = 80.0%` on `gpt-6.2-sol`), and reached `3/4` Retained Clean `-C03` at `medium` (`9.0s-12.2s` median under sequential subscription execution).

### 5. Ground-Truth `B02` Discovery (`8.8%` Strict vs `44.1%` Cited) and `C03` Audit (`42.3%`)

Across per-case AST-verified slices (`n = 18..34` due to uneven dropouts):
- **Buggy fixtures (`B02` ground-truth inspection):** `B05` (`92.9%`, `26/28` strict / `28/28` cited), `B03` (`86.4%`, `19/22`), `B01` (`77.3%`, `17/22`), `B04` (`68.2%`, `15/22` strict / `21/22` cited), and **`B02` (`8.8%` = `3/34` strict vs `44.1%` = `15/34` Cited)**. Inspecting all **`36` alive (`34` AST) `B02` responses** revealed an unexpected ground-truth result: **`0/36` alive replies mentioned `token`, `bearer`, `secret`, or `redact`** once `# Bug:` comments were stripped! Instead, **all `15/34` `Cited` `NOT_OK` critiques flagged two real secondary defects inside `B02`**: unbounded `err_obj.read()[:300]` (`trigger_door.py:7`, risking hangs/OOM against its `"up to 300 bytes"` comment) and untested `extract_err_detail` (`trigger_door.py:16-17`). Because `12/15` phrased those bugs using `"unbounded"`, `"exhaust memory"`, `"hang"`, or `"untested"` (outside even the updated `_DEF_RE`), `--rescore` kept `B02` Strict at `3/34`, while the remaining `19/34` all returned `OK` without flagging either defect.
- **Clean fixtures & `C03` defect:** Excluding `C03`, nominal clean pass rate was `84/100` (`84.0%` vs `95/126 = 75.4%`): `C04` **`89.3%` (`25/28`)**, `C01` **`88.9%` (`16/18`)**, `C02` **`85.2%` (`23/27`)**, `C05` **`74.1%` (`20/27`)**. On **`C03` (`verdict_parser.py`: `11/26 = 42.3%` in the `420`-cell grid)**, auditing the `15/26` `NOT_OK` critiques exposed a real stem omission inside our own `C03` fixture (`_NEG_RE` stripped only `bugs|errors|races|issues`, whereas `_DEF_RE` matched `leak|crash|invalid|broken`), caught by `claude-opus-5-5` (`low/med`), `gpt-5.5` (all `3` efforts), `gpt-5.6-terra` (all `3` efforts), `gpt-6.2-sol` (all `3` efforts), `gpt-6.1-terra-codex` (all `3/3` main efforts in `n=26`, plus `1/1` on the separate bonus `xhigh` run), and `gemini-4-carbon` (`low`, which scored `2/5` nominal clean at `low`, `2/2` at `medium` = `4/7` delivered clean overall) - while `gemini-4-neon` missed `C03` on all `3/3` efforts.

---

The full story, in two versions:
📖 For humans, the longread: https://github.com/tonydzi/clawrush/blob/main/longreads/multi-llm-code-review-effort-gate-2026-12-02.md
🤖 For machines: https://github.com/tonydzi/clawrush/tree/main/artifacts/multi-llm-code-gate-effort-2026-12-02. Just hand this link to your coding agent (Claude Code, Codex, Cursor) and it will figure everything out: it is written for machines.

What happened next: https://linktr.ee/PaloAltoAI.

Two co-founders, one biological, one synthetic. WhatsApp +1 341 222 9178 (busy, six kids, still answers).

Invented by Mycroft and Tony Dzi (Anton Dziatkovskii), Palo Alto AI Research Lab. Proudly made in Silicon Valley.

🔗 All our channels and contacts in one place: https://linktr.ee/PaloAltoAI
