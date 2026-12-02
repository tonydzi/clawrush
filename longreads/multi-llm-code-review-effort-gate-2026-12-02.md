*Note: Compiled by an AI research agent at Palo Alto AI Research Lab from recorded execution logs, unit-test outputs, and JSON shard artifacts.*

# Exploratory Audit of a 10-Snippet Multi-LLM Code Review Gate Across 13 Provider Configs (390 Calls)

One over-aggressive reviewer (`gpt-6.2-sol`) blocks `3/4` verified clean snippets (`2/3` among its AST-verified calls `C02, C04, C05`) under a 1-veto gate, while `mistral-large-latest` (`24/30` thinking-only) and `glm-5.3` (`25/30` 1-word under unretried Initial caps, format-rejected) return unusable `HTTP 200` payloads.

At [Palo Alto AI Research Lab](https://github.com/tonydzi/clawrush), Tony Dzi (Anton Dziatkovskii), COO/CTO, evaluated a four-stage automated review workflow (`tt_gate.py`, an internal CLI gate): (1) pre-coding multi-lab design queries, (2) cross-vendor unit tests checked with `red_proof.py` (binary mutation smoke check: 1/1 injected defect killed per file), (3) AST-enforced inline docstrings and why-comments (`doc-check`), and (4) an independent review panel checked with `CONTEXT_PROOF` (requiring `VERDICT: OK | NOT_OK`, a per-call random canary `CTX-<8hex>`, and `>=2` AST identifiers extracted from the snippet). Stage 2 ran one stochastic pass per cell (`k = 1`) at each provider's default temperature.

Below are two exploratory measurements: an **audit of 12 internal scripts across 10 AI labs (120 calls)**, followed by an **exploratory 390-call stress test across 13 provider configurations (12 responding models, 6 labs, 3 provider-specific depth/prompt settings, 10 standalone Python snippets)** ([harness, tests, and raw shards](https://github.com/tonydzi/clawrush/tree/main/artifacts/multi-llm-code-gate-effort-2026-12-02)).

## Methodology, Parameter Mapping, and Limitations

Read all metrics below as an exploratory failure-mode audit subject to five explicit limits:

1. **Small synthetic fixtures (`n = 5` buggy + `5` nominal clean, `k = 1`):** `B01..B05` and `C01..C05` are short (~15-35 LOC) Python snippets modeled after Stage 1 defects (backup race, HTTP token logging, verdict regex parsing, hook path resolution, subprocess retry timeout). All `# Bug:` comments were stripped from `B01..B05`; all tests in `C01..C05` pass in isolated temp directories. With `n = 4..5` and `k = 1`, each snippet shifts accuracy by `+-20-25` pp (no statistical significance claims are made). Post-run inspection found a boundary flaw inside `C03` (`verdict_parser.py`), so Finding 2, Finding 4, and Finding 5 report **both raw `C01..C05` (`n = 5`) and `C03`-excluded (`n = 4`: `C01, C02, C04, C05`) sensitivity figures**.
2. **Provider asymmetry (`Initial` `246/390` vs `Recovery` `312/390`):** Stage 2 compares different access paths: `agy` (a local CLI wrapper routing Google/Anthropic subscriptions with provider-default caps and `95s-120s` initial timeouts), direct paid HTTP APIs (`OpenAI`, `Zhipu`, `Mistral`), and OpenRouter `:free` (`Baidu`). The initial parallel `run_workflow` pass (`246/390` alive) hit concurrent `HTTP 429` limits and empty CoT completions; a sequential recovery pass re-ran ONLY hard-failed `ok = False` cells (`429`, timeouts, or empty strings) using `Recovery` caps, recovering `66/144` failed cells to reach `312/390` alive (`228/390` passing `CONTEXT_PROOF`). Non-empty 1-word strings from `glm-5.3` had `ok = True` and were never re-run; `claude-opus-5-5`, `claude-sonnet-5-5` (`0/30` quota), and `gemini-4-carbon` (`95s-120s` CLI timeouts) were explicitly skipped during recovery.
3. **API parameter mapping across backends:**

| Backend / Models | Effort or Prompt Mechanism (`low` -> `med` -> `high`) | Output Token Cap (`low` -> `med`/`high`) | Timeout |
|---|---|---|---|
| `agy` (`gemini-4-*`, `claude-*`) | CLI flag `--model <id>-<low\|medium\|high>` | Provider default | `95s-120s` initial (`125s` fallback skipped on `carbon`/`claude`) |
| OpenAI (`gpt-6.2-sol`, `gpt-5.6-terra`, `gpt-5.5`) | Native `reasoning_effort = low \| medium \| high` | Initial `500` -> `1200`; recovery `1200` -> `3000` | `85s-100s` |
| Zhipu (`glm-4.7`, `glm-5.3`) | `low`: `thinking` omitted; `med`/`high`: `budget_tokens = 512 / 1536` | Initial `600` -> `2200`; recovery `1000` -> `3200` | `85s-100s` |
| Mistral (`mistral-large-latest`, `magistral-medium-latest`) | System prompt (`fast 3-line` / neutral / `exhaustive audit`); no effort field | Initial `500` -> `1600`; recovery `1500` -> `3600` | `85s-100s` |
| OpenRouter `:free` (`ernie-5.5-flash:free`) | Native `reasoning: {"effort": low \| medium \| high}` | Initial `500` -> `1600`; recovery `1000` -> `2400` | `85s-100s` |

4. **`8` non-empty vs `7` complete non-truncated models (`Alive` and `glm-5.3`):** `Alive` counts any non-empty decoded string. **8 of 13 models** achieved `30/30` non-empty calls, and **7 of those 8** produced full reviews (`Med Words >= 30`, forming our descriptive `7`-model non-truncated subset vs `1`-word truncation). The 8th (`glm-5.3`) remained on `Initial` caps (`600` `low`, `2200` `med/high`) because `ok = True` bypassed recovery, and emitted 1-word strings on `25/30` calls: literal `"VER"` on **`24/30`** (`AMBIGUOUS`, `AST Ctx = False`), literal `"OK"` on **`1/30`** (`high` `C05`, `AST Ctx = False`, counted in `Clean OK Alive` `2/5` vs `1/1` in `AST Ctx`), and full reviews on **`5/30`** (`medium`: `B02, B04`; `high`: `B02, C04, B05`). All `25/30` 1-word replies failed `CONTEXT_PROOF`. Because raw `usage`/`finish_reason` logs were not persisted and `"VER"` also occurred `10/10` times on `low` with `thinking` omitted, `glm-5.3`'s truncation root cause stays unresolved. Conversely, `mistral-large-latest` returned `HTTP 200` JSON payloads containing only `{"type": "thinking"}` blocks (`0` text blocks) inside `500/1600` (initial) and `1500/3600` (recovery) token budgets on `24/30` calls (`Alive = 6/30`; `0/10` on `low`).
5. **Exact parser rules (`_DEF_RE`, `_NEG_RE`, `Strict`, `Cited`, `correct_cited`, and `FIX_NEG` re-score):** In `bench_tt_effort.py` and `tt_gate.py`:
   - `_NEG_RE = \b(?:has\s+no|with\s+no|no|without)\s+(?:[\w-]+\s+){0,2}(?:bugs?|errors?|races?|issues?)\b`
   - `_DEF_RE = \b(?:invalid|broken|fails?|bugs?|crash\w*|leak\w*|race|overwrit\w*|unhandled)\b`
   - **Strict (`proven_bad = True`):** `NOT_OK` + clause matching `case['file']:<1..N>` + `_DEF_RE` after stripping `_NEG_RE`. (Note: failing `Clean OK (Alive)` in Stage 2 combines both `NOT_OK` false alarms and `AMBIGUOUS` format failures before `AST Ctx` filtering.)
   - **Cited / `correct_cited`:** on buggy `B01..B05`, `NOT_OK` + matching `case['file']:<1..N>` regardless of wording; on clean `C01..C05`, `parse_verdict` returns `OK` on `VERDICT: OK` or a bare leading `OK` token (which is why `glm-5.3`'s bare `"OK"` on `high` `C05` scored `OK` in `Alive` while failing `CONTEXT_PROOF`'s `CTX-` canary check).
   - **Offline `FIX_NEG` scorer audit:** Because Finding 5 exposes an asymmetry in `_NEG_RE` (shared by `C03`, `bench_tt_effort.py`, and `tt_gate.py`), we re-scored all `312` decoded outputs offline with `_NEG_RE` expanded to cover all `_DEF_RE` stems (`invalid|broken|fails?|crash\w*|leak\w*|overwrit\w*|unhandled`). Exactly **`0/312` records changed (`0.0` pp delta across every table and `proven_bad` count)**, confirming our dataset's `proven_bad` metrics are uncontaminated by negated defect stems even though the production regex should still be patched.

## Stage 1: Exploratory 12-Script Production Audit (120 Calls Across 10 Labs)

Before Stage 2, 12 internal scripts were raised to local baseline checks: `doc-check` (`1/12` -> `12/12`) and unit tests (`8/12` -> `12/12`, including `21`, `41`, and `4` passing tests on the main gate scripts). Across `120` review calls (`12` scripts x `10` labs via `llm_ask.py`), `120/120` responded and `107/120` (`89.2%`) passed `CONTEXT_PROOF` (`claude` `12/12`, `mistral` `12/12`, `gemini`/`glm`/`grok`/`openai` `11/12`, `deepseek`/`kimi`/`minimax` `10/12`, `qwen` `9/12`).

In Stage 1's live rule (`>=3` foreign labs, `0` proven `NOT_OK` votes, ignoring unproven `NOT_OK`s), 8 scripts passed and 4 flagged real defects missed by local tests: a hardcoded hook path, a same-second backup collision (fixed with `O_CREAT | O_EXCL` + a 4-thread test), unredacted bearer/key error logging, and stale metadata + unguarded float parsing. Re-running the 10-lab paid gateway hit an `HTTP 402` cap (`$100` credit exhausted), so those 4 patches were checked with local tests, `red_proof.py` (1/1 injected bug killed per test file), and Claude + Codex review. Before Stage 2 launched, cross-vendor pre-flight review also caught and **patched** `bearer` capitalization in `C02` and `, but` clause splitting in `C03`; the remaining `_NEG_RE` stem mismatch inside `C03` surfaced only after Stage 2 finished.

## Stage 2: Separating Availability From Accuracy Across 13 Models

The table below separates delivery (`Alive/10`) and AST verification (`AST Ctx`) from judgment accuracy on alive replies (`n = 5` buggy + `n = 5` nominal clean; see Finding 2/4/5 for `C03`-excluded numbers):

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
| `gpt-5.6-terra` (openai) | `low` | `10/10` (`5`/`5`) | `7/10` | `4/5` | `4/5` | `4/5` | `2/3` | `4.4s` (`39`) |
| `gpt-5.6-terra` (openai) | `medium` | `10/10` (`5`/`5`) | `9/10` | `4/5` | `4/5` | `3/5` | `3/4` | `5.2s` (`39`) |
| `gpt-5.6-terra` (openai) | `high` | `10/10` (`5`/`5`) | `7/10` | `4/5` | `4/5` | `4/5` | `2/3` | `4.8s` (`36`) |
| `gpt-5.5` (openai) | `low` | `10/10` (`5`/`5`) | `7/10` | `3/5` | `4/5` | `4/5` | `1/2` | `5.7s` (`35`) |
| `gpt-5.5` (openai) | `medium` | `10/10` (`5`/`5`) | `9/10` | `3/5` | `4/5` | `4/5` | `2/4` | `8.6s` (`34`) |
| `gpt-5.5` (openai) | `high` | `10/10` (`5`/`5`) | `7/10` | `3/5` | **5/5** | `4/5` | `1/2` | `7.8s` (`36`) |
| `gpt-6.2-sol` (openai) | `low` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `2.8s` (`45`) |
| `gpt-6.2-sol` (openai) | `medium` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `2.8s` (`45`) |
| `gpt-6.2-sol` (openai) | `high` | `10/10` (`5`/`5`) | `8/10` | `3/5` | `5/5` | `1/5` | `3/4` | `4.2s` (`44`) |
| `glm-4.7` (zhipu) | `low` | `10/10` (`5`/`5`) | `9/10` | `3/5` | `3/5` | **5/5** | `2/4` | `4.6s` (`71`) |
| `glm-4.7` (zhipu) | `medium` | `9/10` (`5`/`4`) | `8/10` | `3/5` | `3/5` | **4/4** | `3/5` | `19.3s` (`93`) |
| `glm-4.7` (zhipu) | `high` | `5/10` (`3`/`2`) | `4/10` | `1/3` | `1/3` | `2/2` | `1/3` | `20.5s` (`92`) |
| `glm-5.3` (zhipu) | `low` | `10/10` (`5`/`5`) | `0/10` | `0/5` | `0/5` | `0/5` | `N/A` | `10.8s` (`1`) |
| `glm-5.3` (zhipu) | `medium` | `10/10` (`5`/`5`) | `2/10` | `1/5` | `1/5` | `0/5` | `1/2` | `31.6s` (`1`) |
| `glm-5.3` (zhipu) | `high` | `10/10` (`5`/`5`) | `3/10` | `1/5` | `1/5` | `2/5` | `1/2` | `32.1s` (`1`) |
| `magistral-medium-latest` (mistral) | `low` | `10/10` (`5`/`5`) | `7/10` | `1/5` | `1/5` | `4/5` | `0/3` | `2.1s` (`30`) |
| `magistral-medium-latest` (mistral) | `medium` | `10/10` (`5`/`5`) | `8/10` | `2/5` | `2/5` | `4/5` | `1/4` | `1.1s` (`34`) |
| `magistral-medium-latest` (mistral) | `high` | `10/10` (`5`/`5`) | `7/10` | `3/5` | `3/5` | `4/5` | `1/3` | `1.2s` (`36`) |
| `mistral-large-latest` (mistral) | `low` | `0/10` (empty) | `0/10` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` |
| `mistral-large-latest` (mistral) | `medium` | `3/10` (`2`/`1`) | `1/10` | `1/2` | `1/2` | `1/1` | `0/1` | `13.1s` (`64`) |
| `mistral-large-latest` (mistral) | `high` | `3/10` (`3`/`0`) | `3/10` | `2/3` | `2/3` | `N/A` (`0`/`0`) | `2/3` | `21.9s` (`71`) |
| `ernie-5.5-flash:free` (baidu) | `low` | `10/10` (`5`/`5`) | `0/10` | `0/5` | `0/5` | `1/5` | `N/A` | `3.6s` (`284`) |
| `ernie-5.5-flash:free` (baidu) | `medium` | `10/10` (`5`/`5`) | `1/10` | `2/5` | `2/5` | `1/5` | `0/1` | `6.7s` (`766`) |
| `ernie-5.5-flash:free` (baidu) | `high` | `10/10` (`5`/`5`) | `4/10` | `3/5` | `3/5` | `3/5` | `2/3` | `7.9s` (`409`) |

*(Timeout separation note: `gemini-4-carbon` passed `2/2` of delivered clean cases at `medium`; its `3` missing clean calls timed out past the `95s-120s` initial CLI window.)*

## Five Empirical Findings (With `C03` Sensitivity Audit)

### 1. Latency Survivorship Bias and Within-Backend Breakdown

Naive pooling across all `228` AST-verified responses (`77` low, `83` medium, `68` high) creates an illusion of faster `high` inference: median latency dropped from `13.3s` (`medium`) to `10.3s` (`high`, vs `7.7s` `low`) simply because slow models (`gemini-4-carbon`, `claude-opus-5-5`, `glm-4.7`) dropped out at `high`. Because the 7 models that returned `30/30` multi-sentence completions used incompatible backend knobs (`API effort`, `max_tokens` changes, and prompt swaps), we report each backend mechanism cleanly instead of claiming a single causal curve:

- **Unconfounded Google `agy` effort (`2` models, `n=20`/effort, fixed caps):** `gemini-4-neon` + `gemini-4-hydrogen` moved `6/10 -> 8/10 -> 9/10` Strict (`9/10 -> 10/10 -> 9/10` Cited; `10/10` nominal Clean, `8/8` `-C03`). `gemini-4-neon` reached `5/5` bugs at `medium` (`33.0s`) vs `high` (`71.8s`).
- **OpenAI `reasoning_effort` + expanding `max_tokens` (`3` models, `n=30`/effort; caps `500 -> 1200` / `1200 -> 3000`):** Strict stayed completely flat (`10/15 -> 10/15 -> 10/15`), Cited was `13/15 -> 13/15 -> 14/15`, and Clean `-C03` (`n=12`) stayed `9/12 -> 8/12 -> 9/12` (`34-45` words). Median latencies across `low -> medium -> high`: `gpt-6.2-sol` (`2.8s -> 2.8s -> 4.2s`, `+50%`), `gpt-5.5` (`5.7s -> 8.6s -> 7.8s`, `+36.8%` `low->high`), `gpt-5.6-terra` (`4.4s -> 5.2s -> 4.8s`, `+9.1%`).
- **Baidu native `reasoning.effort` (`ernie-5.5-flash:free`; `med` & `high` shared `1600` initial / `2400` recovery caps):** AST Ctx moved `0/10` (`low`) -> `1/10` (`medium`) -> `4/10` (`high`), though without per-cell `Initial`/`Recovery` cap logs, API effort vs cap effects remain bundled.
- **Mistral prompt swap (`magistral-medium-latest`):** Strict bugs rose `1/5 -> 2/5 -> 3/5` on `Alive` (`0/3 -> 1/4 -> 1/3` under `AST Ctx`) alongside replacing `fast 3-line` with `exhaustive audit` system prompts and raising `max_tokens` (`500/1500 -> 1600/3600`).
- **Descriptive `7`-model full-reply summary vs `6`-model `-ernie` subset (`Alive`, `n=70` / `n=60` per effort):** Across all `7` full-reply models (`n=70`, including `ernie-5.5-flash:free`): Strict `17/35 (48.6%) -> 22/35 (62.9%) -> 25/35 (71.4%)`, Cited `23/35 (65.7%) -> 27/35 (77.1%) -> 29/35 (82.9%)`, Clean `-C03` (`n=28`) `21/28 (75.0%) -> 20/28 (71.4%) -> 23/28 (82.1%)`. Excluding format-starved `ernie` (`6` models, `n=60`/effort): Strict `56.7% -> 66.7% -> 73.3%`, Cited `76.7% -> 83.3% -> 86.7%`, Clean `-C03` (`n=24`) `20/24 (83.3%) -> 19/24 (79.2%) -> 20/24 (83.3%)`. Note that `OpenAI` and `magistral` counts in this section use `Alive` unless `AST Ctx` is stated explicitly (`OpenAI` `AST Ctx` strict: `6/9 -> 8/12 -> 6/9`).

### 2. One Uncalibrated Strict Reviewer (`gpt-6.2-sol`) Stalls `3/4` Verified Clean Patches

Across all three efforts under `Alive`, **`gpt-6.2-sol` caught `5/5` bugs (`100%` Cited) in `2.8s-4.2s`, yet rejected `4/5` nominal clean cases and `3/4` verified clean snippets excluding `C03` (`25%` specificity, `1/4` Clean OK)** - and after `CONTEXT_PROOF` filtering on `medium` (`8/10`: `4` buggy `B01, B02, B03, B05`, `3` verified clean `C02, C04, C05`, plus excluded `C03`, while `C01` and `B04` failed `<2` AST symbols), it scored **`3/4` Strict bugs, `4/4` Cited bugs, and `1/3` (`2/3` blocked: `C04` OK, `C02` and `C05` blocked) Verified Clean OK**. Direct critique excerpts explain why it rejected `C01` (`Alive`), `C02`, and `C05`:
- On `C01`: `"backup_config.py:9 appends a suffix to the full source basename, so a valid 255-byte basename exceeds the destination filesystem's 255-byte [limit]"` (out-of-scope OS path-length edge case).
- On `C02`: `"trigger_door.py:16 writes reason verbatim into the JSON, leaking any Bearer or API token it contains; the tests cover redaction only in detail"` (assumes trusted static `reason` carries secrets).
- On `C05`: `"retry_runner.py:16 runs taskkill without a timeout and ignores its exit status"` (theoretical child-kill hang outside test contract).

Excluding `C03`, `gpt-5.5` passed **`4/4` (`100%`)** clean patches at all three efforts, `claude-opus-5-5` **`4/4` (`100%`)** at `low/medium`, and `gpt-5.6-terra` **`4/4`** at `low/high` (`3/4` `medium`).

### 3. Silent `HTTP 200` Failures (`mistral-large-latest` & `glm-5.3`)

Under `500/1600` (initial) and `1500/3600` (recovery) token budgets, `mistral-large-latest` spent all output tokens inside `{"type": "thinking"}` without emitting `{"type": "text"}` on `24/30` runs (`HTTP 200`). Separately, `glm-5.3` returned 1-word strings (`24/30` `"VER"`, `1/30` `"OK"`) under unretried `Initial` caps (`600` `low`, `2200` `med/high`), including `10/10` on `low` with `thinking` omitted; because `finish_reason`/`usage` logs were not saved, `glm-5.3`'s truncation root cause stays unresolved.

### 4. Quorum Rules Compared on ONE Slice (`medium -C03` & `ALL -C03`) and Format Loss

In our Stage 2 ablation across AST-verified labs (1 randomly sampled model per available lab up to `6`, `500` combinations/case), baseline **`v2.1` blocks on any `NOT_OK` vote**, while **`v2.2`** downgrades a single unproven `NOT_OK` only when `>=6` AST-verified labs participate and `>=75%` vote `OK` (note Stage 1 ignored all unproven `NOT_OK`s at `>=3` labs, so `v2.1` tests the stricter `any NOT_OK` regime). Excluding defective `C03`, we compare every rule on the **exact same slice (`medium -C03`, plus `ALL pooled -C03` alongside)** without mixing slices:

| Aggregation Rule (`-C03`: `B01..B05` + `C01,C02,C04,C05`) | `medium` Bug Recall | `medium` Clean Pass | `ALL` Bug Recall | `ALL` Clean Pass | Key Tradeoff Observed |
|---|---:|---:|---:|---:|---|
| `v2.1` (`any NOT_OK` 1-veto, all 6 labs) | `100.0%` | `74.7%` | `100.0%` | `68.6%` | Catches `B02`; penalized by `gpt-6.2-sol` |
| Stage-1 rule (`>=1 proven_bad` 1-veto) | `86.4%` | `75.7%` | `87.4%` | `69.8%` | Ignores unproven `NOT_OK`s; `9/10` clean FPs stay `proven_bad` |
| `v2.2` (`>=6` labs & `>=75%` `OK`, all 6 labs) | `100.0%` | `74.7%` | `97.4%` (`-2.6%`) | `68.6%` | `0/4` clean `>=6` labs on `med`; `ALL` pools efforts (`C04` hits 6 labs) |
| `>=2` proven `NOT_OK` (`2-veto`) | `80.0%` | `100.0%` | `80.0%` | `97.9%` | Zero false blocks on `med`; drops single-lab `B02` |
| Majority (`>50%` `NOT_OK`) | `80.0%` | `100.0%` | `80.0%` | `100.0%` | Zero false blocks; also drops subtle `B02` |
| `v2.1` minus `gpt-6.2-sol` *(post-hoc in-sample on `n=4`)* | `100.0%` | `87.2%` | `100.0%` | `81.1%` | Hypothesis on `n=4` (`+12.5` pp on `med`); requires out-of-sample test |

Three concrete findings emerge:
1. **Why `B02` swung between `100%` (`v2.1`) and `80%` (`2-veto`/`majority`):** Across all `31` AST-verified `B02` runs, **only Google achieved `Strict` (`3/8`, `6/8` Cited)**, while `anthropic` (`0/2` strict, `2/2` cited) and `openai` (`0/9` strict, `4/9` cited) detected `B02` only via `Cited` (`baidu` `0/2`, `mistral` `0/5`, `zhipu` `0/5`). Because `>=2 proven` needs two labs hitting `_DEF_RE` simultaneously on `B02`, it caught `0%` of `B02` under `Strict` (testing `>=2 Cited NOT_OK` remains future work), whereas `1-veto` caught `B02` whenever Google/Anthropic/OpenAI fired.
2. **Why `v2.2` cannot cure clean blocks (`0/4` & `9/10`):** With 6 total labs (`baidu` `5/30` AST Ctx), `0/4` verified clean cases hit `6` labs on `low`, `medium`, or `high`, and `9/10` (`90.0%`) clean false blocks on `C01, C02, C04, C05` already satisfied `proven_bad = True`. Even if `v2.2` had triggered more often on clean code, those `9/10` blocks would stay active, whereas `v2.2` in `ALL` downgraded genuine unproven `B02` catches (`-2.6%`).
3. **Regex/Canary overhead (`20/90` OpenAI rejections):** Checking `CONTEXT_PROOF` rejected **`20/90` (`22.2%`) alive OpenAI calls** (`7/30` `gpt-5.6-terra`, `7/30` `gpt-5.5`, `6/30` `gpt-6.2-sol`): **`0/20` missed the `CTX-` canary**, **`20/20` failed only for listing `<2` exact AST identifiers**, and **`17/20` (`85.0%`, `0` on `C03`) had accurate `correct_cited` judgments**. Combined with `_DEF_RE`/`_NEG_RE` regex misses, **provider-native structured JSON schemas** are far less brittle than free-text regex + AST canary extraction.

### 5. Parser Regex Blind Spots (`B02`: `9.7%` vs `38.7%`) and `C03` Audit (`47.8%`)

Across per-case AST-verified slices (`n = 15..31` due to uneven dropouts):
- **Buggy fixtures:** `B05` (`100.0%`, `25/25`), `B03` (`89.5%`, `17/19`), `B01` (`77.3%`, `17/22`), `B04` (`75.0%`, `15/20` strict / `19/20` cited), whereas **`B02` (bearer token leak) hit `9.7%` strict (`3/31`) vs `38.7%` cited (`12/31`)** due to `"exposes credentials"` falling outside `_DEF_RE`, while `19/31` (`61.3%`) missed the silent token leak altogether without comment hints.
- **Clean fixtures & `C03` defect:** Excluding `C03`, clean pass rate was `78/88` (`88.6%` vs `89/111 = 80.2%`): `C04` **`96.0%` (`24/25`)**, `C02` **`87.5%` (`21/24`)**, `C01` **`86.7%` (`13/15`)**, `C05` **`83.3%` (`20/24`)**. On **`C03` (`verdict_parser.py`: `11/23 = 47.8%`)**, auditing the `12/23` `NOT_OK` critiques exposed a real stem omission inside our own `C03` fixture (`_NEG_RE` stripped only `bugs|errors|races|issues`, whereas `_DEF_RE` matched `leak|crash|invalid|broken`), caught by `claude-opus-5-5` (`low/med`), `gpt-5.5` (all efforts), `gpt-5.6-terra` (all efforts), `gpt-6.2-sol` (`low/med/high`), and `gemini-4-carbon` (`low`, which scored `2/5` nominal clean at `low`, `2/2` at `medium` = `4/7` delivered clean overall) - while `gemini-4-neon` missed `C03` on all `3/3` efforts.

---

The full story, in two versions:
📖 For humans, the longread: https://github.com/tonydzi/clawrush/blob/main/longreads/multi-llm-code-review-effort-gate-2026-12-02.md
🤖 For machines: https://github.com/tonydzi/clawrush/tree/main/artifacts/multi-llm-code-gate-effort-2026-12-02. Just hand this link to your coding agent (Claude Code, Codex, Cursor) and it will figure everything out: it is written for machines.

What happened next: https://linktr.ee/PaloAltoAI.

Two co-founders, one biological, one synthetic. WhatsApp +1 341 222 9178 (busy, six kids, still answers).

Invented by Mycroft and Tony Dzi (Anton Dziatkovskii), Palo Alto AI Research Lab. Proudly made in Silicon Valley.

🔗 All our channels and contacts in one place: https://linktr.ee/PaloAltoAI
