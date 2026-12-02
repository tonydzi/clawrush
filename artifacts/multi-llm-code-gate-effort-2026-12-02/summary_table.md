# Multi-LLM Multi-Effort Code-Gate Benchmark Summary
- Total models: 14 (6 labs) · Total calls: 420 · Alive: 342 · AST context OK: 254

| Model | Family | Effort | Alive | AST Ctx | Bug Recall (Strict `file:line`) | Clean Spec (`OK`) | Gate Acc (`/10`) | Unproven FP on Clean | Med Sec | Med Words |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claude-opus-5-5 | anthropic | high | 2/10 | 2/10 | 1/5 (1/5 any) | 0/5 | 1/10 | 0 | 21.0s | 131 |
| claude-opus-5-5 | anthropic | low | 10/10 | 9/10 | 4/5 (5/5 any) | 4/5 | 8/10 | 0 | 20.6s | 92 |
| claude-opus-5-5 | anthropic | medium | 10/10 | 10/10 | 4/5 (5/5 any) | 4/5 | 8/10 | 0 | 18.1s | 121 |
| claude-sonnet-5-5 | anthropic | high | 0/10 | 0/10 | 0/5 (0/5 any) | 0/5 | 0/10 | 0 | 0.0s | 0 |
| claude-sonnet-5-5 | anthropic | low | 0/10 | 0/10 | 0/5 (0/5 any) | 0/5 | 0/10 | 0 | 0.0s | 0 |
| claude-sonnet-5-5 | anthropic | medium | 0/10 | 0/10 | 0/5 (0/5 any) | 0/5 | 0/10 | 0 | 0.0s | 0 |
| ernie-5.5-flash:free | baidu | high | 10/10 | 4/10 | 2/5 (3/5 any) | 3/5 | 5/10 | 0 | 7.9s | 409 |
| ernie-5.5-flash:free | baidu | low | 10/10 | 0/10 | 0/5 (0/5 any) | 1/5 | 1/10 | 0 | 3.6s | 284 |
| ernie-5.5-flash:free | baidu | medium | 10/10 | 1/10 | 2/5 (3/5 any) | 1/5 | 3/10 | 0 | 6.7s | 766 |
| gemini-4-carbon | google | high | 3/10 | 3/10 | 3/5 (3/5 any) | 0/5 | 3/10 | 0 | 91.3s | 81 |
| gemini-4-carbon | google | low | 10/10 | 10/10 | 5/5 (5/5 any) | 2/5 | 7/10 | 0 | 62.0s | 66 |
| gemini-4-carbon | google | medium | 7/10 | 7/10 | 4/5 (5/5 any) | 2/5 | 6/10 | 0 | 83.7s | 68 |
| gemini-4-hydrogen | google | high | 10/10 | 10/10 | 4/5 (4/5 any) | 5/5 | 9/10 | 0 | 23.1s | 59 |
| gemini-4-hydrogen | google | low | 10/10 | 10/10 | 3/5 (4/5 any) | 5/5 | 8/10 | 0 | 11.3s | 42 |
| gemini-4-hydrogen | google | medium | 10/10 | 10/10 | 3/5 (5/5 any) | 5/5 | 8/10 | 0 | 16.0s | 53 |
| gemini-4-neon | google | high | 10/10 | 10/10 | 5/5 (5/5 any) | 5/5 | 10/10 | 0 | 71.8s | 77 |
| gemini-4-neon | google | low | 10/10 | 10/10 | 3/5 (5/5 any) | 5/5 | 8/10 | 0 | 31.8s | 56 |
| gemini-4-neon | google | medium | 10/10 | 10/10 | 5/5 (5/5 any) | 5/5 | 10/10 | 0 | 33.0s | 63 |
| glm-4.7 | zhipu | high | 5/10 | 4/10 | 1/5 (1/5 any) | 2/5 | 3/10 | 0 | 20.5s | 92 |
| glm-4.7 | zhipu | low | 10/10 | 9/10 | 1/5 (3/5 any) | 5/5 | 6/10 | 0 | 4.6s | 71 |
| glm-4.7 | zhipu | medium | 9/10 | 8/10 | 3/5 (3/5 any) | 4/5 | 7/10 | 0 | 19.3s | 93 |
| glm-5.3 | zhipu | high | 10/10 | 3/10 | 1/5 (1/5 any) | 2/5 | 3/10 | 0 | 32.1s | 1 |
| glm-5.3 | zhipu | low | 10/10 | 0/10 | 0/5 (0/5 any) | 0/5 | 0/10 | 0 | 10.8s | 1 |
| glm-5.3 | zhipu | medium | 10/10 | 2/10 | 0/5 (1/5 any) | 0/5 | 0/10 | 0 | 31.6s | 1 |
| gpt-5.5 | openai | high | 10/10 | 7/10 | 3/5 (5/5 any) | 4/5 | 7/10 | 0 | 7.8s | 36 |
| gpt-5.5 | openai | low | 10/10 | 7/10 | 3/5 (4/5 any) | 4/5 | 7/10 | 0 | 5.7s | 35 |
| gpt-5.5 | openai | medium | 10/10 | 9/10 | 3/5 (4/5 any) | 4/5 | 7/10 | 0 | 8.6s | 34 |
| gpt-5.6-terra | openai | high | 10/10 | 7/10 | 3/5 (4/5 any) | 4/5 | 7/10 | 0 | 4.8s | 36 |
| gpt-5.6-terra | openai | low | 10/10 | 7/10 | 4/5 (4/5 any) | 4/5 | 8/10 | 0 | 4.4s | 39 |
| gpt-5.6-terra | openai | medium | 10/10 | 9/10 | 4/5 (4/5 any) | 3/5 | 7/10 | 0 | 5.2s | 39 |
| gpt-6.1-terra-codex | openai | high | 10/10 | 8/10 | 4/5 (5/5 any) | 2/5 | 6/10 | 0 | 10.7s | 33 |
| gpt-6.1-terra-codex | openai | low | 10/10 | 9/10 | 4/5 (5/5 any) | 1/5 | 5/10 | 1 | 9.0s | 36 |
| gpt-6.1-terra-codex | openai | medium | 10/10 | 9/10 | 3/5 (5/5 any) | 3/5 | 6/10 | 0 | 12.2s | 39 |
| gpt-6.2-sol | openai | high | 10/10 | 8/10 | 3/5 (5/5 any) | 1/5 | 4/10 | 0 | 4.2s | 44 |
| gpt-6.2-sol | openai | low | 10/10 | 8/10 | 3/5 (5/5 any) | 1/5 | 4/10 | 0 | 2.8s | 45 |
| gpt-6.2-sol | openai | medium | 10/10 | 8/10 | 3/5 (5/5 any) | 1/5 | 4/10 | 0 | 2.8s | 45 |
| magistral-medium-latest | mistral | high | 10/10 | 7/10 | 3/5 (4/5 any) | 4/5 | 7/10 | 1 | 1.2s | 36 |
| magistral-medium-latest | mistral | low | 10/10 | 7/10 | 1/5 (2/5 any) | 4/5 | 5/10 | 1 | 2.1s | 30 |
| magistral-medium-latest | mistral | medium | 10/10 | 8/10 | 2/5 (2/5 any) | 4/5 | 6/10 | 0 | 1.1s | 34 |
| mistral-large-latest | mistral | high | 3/10 | 3/10 | 2/5 (2/5 any) | 0/5 | 2/10 | 0 | 21.9s | 71 |
| mistral-large-latest | mistral | low | 0/10 | 0/10 | 0/5 (0/5 any) | 0/5 | 0/10 | 0 | 0.0s | 0 |
| mistral-large-latest | mistral | medium | 3/10 | 1/10 | 1/5 (1/5 any) | 1/5 | 2/10 | 0 | 13.1s | 64 |

## Quorum Protocol Comparison (`v2.1` vs `v2.2`, 500 sampled panels/case)

| Effort Pool | `v2.1` Bug Recall | `v2.1` Clean Pass | `v2.2` Bug Recall | `v2.2` Clean Pass |
|---|---:|---:|---:|---:|
| low | 100.0% | 46.4% | 100.0% | 46.4% |
| medium | 100.0% | 60.7% | 100.0% | 60.7% |
| high | 97.5% | 40.5% | 97.5% | 40.5% |
| ALL | 100.0% | 48.2% | 97.8% | 48.2% |
