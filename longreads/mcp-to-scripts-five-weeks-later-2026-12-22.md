# I moved four agent routines from MCP to scripts and promised 90M tokens saved per month. Five weeks later I measured again

Anton Dziatkovskii, Palo Alto AI Research Lab · measured and published 2026-12-22

Short version. Of the four routines I "optimized", two had already stopped running by then. The third was watching an event that was over, and my rework made each of its runs twice as expensive. By my calculation the saving shows in one routine: about 30M tokens over five weeks, or about 26M after subtracting what I broke. By order of magnitude that is a quarter of what I promised. Below are the numbers, the measuring script, the data, and five takeaways you can use.

## What I had

I run Claude agents on six machines: live sessions and routines, meaning scheduled tasks the agent does with no human present. They reach mail, calendar, Telegram and the browser through MCP, that is, through model tools. After a tool call the model takes a new turn: it re-reads the accumulated context together with the answer.

On November 17 I counted MCP calls with a script over the last 1000 sessions on each machine. That gave 5,124 sessions with MCP. Four routines were doing pure mechanics: reading registration emails and putting events on a calendar, reading chat threads before an outreach batch, opening a browser to see whether a page had changed. I moved that mechanics into scripts and wrote down an estimate: they remove about 141M input tokens over the measured window, about 90M a month going forward. I did not write down how 141 became 90, and that was already the first mistake. And I promised to measure again in two weeks.

I measured again in five.

## How I measured the second time

The windows are now calendar ones. "Before": October 13 to November 17, 36 days. "After": November 18 to December 22, 35 days. The script went through 90,300 session files from six machines. No model takes part in the measurement, it only parses logs.

The main measure is the whole run of a routine: every model turn, each model response counted once. Input tokens here are the sum of fresh input, cache reads and cache writes. A session that appears in the logs of two machines is counted once. Runs in which the model never answered (a subscription limit, a dropped connection) are shown separately: they have zero recorded tokens and are left out of the medians.

The second measure exists only to compare with the first estimate: a tool call whose name starts with `mcp__`, and the input tokens of the turn that reads its answer. If one turn has several tools, the turn's tokens are split equally between them. This is a way to allocate spend, not the price of the tool itself.

I handed my numbers for two routines to an independent agent whose job was to find a mistake. It recounted with its own code and got the same numbers to the token. That confirms the arithmetic, not the choice of rule. A second agent compared the text against the instruments and found eight inaccuracies, and a third model (GPT) reviewed the logic. After that the main figure of this article changed; more on that below.

## What came out

| Routine | Runs before | after | MCP calls before | after | Input tokens before | after |
|---|---|---|---|---|---|---|
| Luma to calendar | 281 | 28 | 2,141 | 51 | 307.1M | 16.3M |
| DevDay London watcher | 33 | 43 | 198 | 1 | 21.6M | 7.8M |
| Advisor outreach | 7 | 0 | 27 | 0 | 8.2M | 0 |
| Conference talk watcher | 0 | 0 | 0 | 0 | 0 | 0 |

It looks like a win. Now row by row.

**Luma to calendar: there is a saving.** But most of the drop from 307M to 16M is not the script. On November 8, nine days before the rework, I made a separate decision to move this routine from every two hours to once a day. So the comparison worth making is like with like: the daily schedule before the rework against the daily schedule after it.

| Luma, one run a day | Working runs | Median input | Quartiles | Median MCP calls |
|---|---|---|---|---|
| Before the rework, Nov 10–17 (Nov 8 still ran the old schedule, Nov 9 had no runs) | 8 | 2.02M | 1.32–2.50M | 11 |
| After the rework, Nov 18 – Dec 22 | 24 | 0.69M | 0.43–0.85M | 2 |

Median input per run went down by 66%. In 35 days the routine started 28 times: on the other days the logs show no start, and I did not trace the reason. Four of the 28 runs ended with no model response. Mail lookups through MCP were 1,487 in the "before" window and zero after: the script parses the emails now. Over five weeks the routine spent 16.3M tokens. The same 24 working runs at the old mean cost (1.93M) would have taken about 46M. The difference is about 30M tokens over 35 days. This is a calculation, not a measurement: the baseline is only eight runs, and I did not adjust for mail volume in different weeks. I also did not measure the quality of the result here, that is, how many events landed on the calendar correctly.

**DevDay London watcher: I made it worse.** This is where the table misleads the most. While the event was still ahead, a run with the browser cost 1.23M tokens on average. The event took place on November 3. From November 4, before any rework, the routine no longer opened the browser and answered in one turn "the event has passed, delete me": 0.14M tokens. After the rework the same answer cost 0.28M, because a turn to launch the script was added. For a routine that had nothing left to do, the script made each run twice as expensive.

After the rework the routine woke up 43 more times. In 28 runs it ran the script command, got "watch ended on November 3, retire the routine", and went back to sleep until the next day. The other 15 runs failed before the first model turn and left no spend in the logs. In my setup an unattended routine cannot switch itself off: the app rejects that call. The requests to be switched off took 7.8M tokens after the rework and another 1.9M in the two weeks before it. Of the 7.8M, about 3.9M was added by the rework itself. I turned it off on December 22, by hand.

**Advisor outreach: not confirmed.** Its last run was on October 25, three weeks before I "sped it up". It has not run since. There was nothing for the script to save.

**Conference talk watcher: not confirmed.** Last run on October 11, same story.

In the first estimate these two routines accounted for about 60M of the 141M "saved" tokens, 43%. The count over the last 1000 sessions measured the past correctly. My mistake was carrying past spend into the future without checking whether the routine still ran.

The promise, checked. I promised about 90M tokens a month, which is about 105M over 35 days. The calculation gives about 30M from one routine, minus about 4M added by the watcher rework: about 26M, roughly a quarter. This is an order-of-magnitude comparison. The first estimate used a different measure (tokens of the turns after MCP calls) and a different window, and it cannot be converted into the new one exactly.

## What I did not expect

**A run that did nothing costs almost as much as a working one.** I repriced the runs at Claude Sonnet 5.5 [API prices](https://platform.claude.com/docs/en/about-claude/pricing). The cache here is the beginning of the context stored on the API side: it is written the first time at $2.50 per million tokens and then re-read for a few minutes at $0.10. Fresh input costs $2, output $10. For the DevDay watcher, a browser run cost 1.23M tokens and $0.39, and a run of one script command cost 0.28M and $0.25: 77% fewer tokens, only 35% less money. The reason is the cache write: it barely changed, about 90 to 100 thousand tokens per run. That is about two thirds of the price of a browser run and about 90% of the price of a one-command run. A routine that woke up and did nothing has already paid for loading its context. The cheapest run is the one that never started.

**In live sessions the script is barely used.** For Telegram I built one script with batches: the histories of many chats in one call. In five weeks, live sessions called Telegram through MCP 2,131 times and ran the script 109 times. By call count that is about 5%; one script run can replace several calls, so the share of work may be higher; I did not measure batch sizes. An agent in a conversation takes the tool that is in front of it, and a script in a folder does not announce itself. Telegram calls through MCP went down by about 20% (from 2,706). Chains, meaning a call made right after another call to the same server, stayed the same: 1,074 before, 1,064 after. Input tokens on the turns after Telegram calls halved, 246M against 496M, but with 109 script runs I cannot credit that to the script. My forecast that batches would noticeably reduce spend was not confirmed.

**The biggest line item grew.** Browser: 20,079 calls and 4.4B input tokens on the turns after them before, 26,617 calls and 5.5B after. After the rework that is 56% of all input tokens on turns that follow MCP calls. In live sessions my scripts did not replace the browser: it is forms and live sites with no API.

## What to do with this

1. **Before optimizing a routine, check the date of its last run.** One command. It would have taken two of my four routines off the list.
2. **Measure by calendar windows and compare like with like.** On a busy machine 1000 sessions is a few days, on a quiet one more than a month. And when I mixed two schedules in one median, I got 12M a month where the same-schedule calculation gives about 30M over five weeks.
3. **Frequency first, then the content of a run.** For my routine, going from twelve runs a day to one removed 11 runs out of 12. After the script, the median of the remaining run is two thirds lower.
4. **Keep the "did anything change" check outside the model.** The scheduler runs a script, and the script wakes the model only on a change. A routine that wakes the model so the model can run a script pays for the wake-up every day. That is exactly the trap I walked into.
5. **Send the "turn me off" message somewhere it gets read.** Mine sat for seven weeks in reports I did not open: 42 times in a row, starting November 4.

## How to check the calculations

The measuring script: [mcp_census3.py](https://github.com/tonydzi/clawrush/blob/main/tools/mcp_census3.py). It reads Claude Code session logs in JSONL and calls no model.

```
python3 mcp_census3.py --root <folder with logs> --out out.json \
  --window before=2026-10-13:2026-11-17 --window after=2026-11-18:2026-12-22
```

The summary data for the four routines, from which the tables are built: [summary.json](https://github.com/tonydzi/clawrush/blob/main/artifacts/mcp-to-scripts-2026-12-22/summary.json). Per-run rows for Luma on the daily schedule, 8 before and 28 after: [luma_runs.json](https://github.com/tonydzi/clawrush/blob/main/artifacts/mcp-to-scripts-2026-12-22/luma_runs.json). The logs themselves contain private conversations and are not published.

Limits of the measurement. Money is computed at API list prices as of December 22, 2026 for one model, while some runs used other models and a subscription, so treat it as an order of magnitude, not a bill. I priced cache writes at the five-minute rate; the logs do not say which one was used. Scripts that a scheduler runs without Claude are not visible in the logs. I did not prove causation: a before and after comparison on one schedule shows a difference, not that all of it comes from the script.

Made by Anton Dziatkovskii, Palo Alto AI Research Lab.
