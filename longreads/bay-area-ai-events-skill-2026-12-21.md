# Need AI events in the Bay Area? Use this skill

Anton Dziatkovskii, Palo Alto AI Research Lab · measured and published 2026-12-21

If you are an engineer or you run a startup, and you plan to be in San Francisco in the first quarter of 2027, you have a scheduling problem. There are hundreds of AI meetups, hack nights, demo days and summits between January and March. They live in different places: Luma pages, a community spreadsheet, the calendars of individual hacker houses, conference sites. None of the pages I checked had all of them.

I built a small open source tool that pulls these sources together and gives you one calendar file. This post explains what it does, the mistake that shaped it, and how to use it.

## The sheet comes first

On 21 December 2026 the first version searched only Luma. It looked reasonable. Then I compared it against the Cerebral Valley community Google Sheet, which people in the Bay Area AI scene maintain by hand.

The sheet had 180 future in-person Bay Area rows. 145 of them were not found by the Luma-only search.

That was the main lesson of the project. This shows a limit of my search, not of Luma: many of those events may well have Luma pages that the search did not reach. But in this comparison the hand-kept sheet was the wider list. So the tool now reads the sheet first and treats everything else as a supplement.

## What the tool pulls

- **The Cerebral Valley sheet**, events and hackathons tabs. The tool reads it first.
- **22 Luma calendars.** AI Tinkerers, AGI House, Frontier Tower, Mox, South Park Commons, Latent Space, Bond AI, The AI Collective, AI Council, Homebrew and others.
- **4 web feeds:** api.cerebralvalley.ai, sanfranciscoaievents.com, foundercal.com and Devpost in-person hackathons.
- **A manual list of community spaces** that publish no feed. They are listed with links for you or your agent to open. They are not scraped, and bot-protected pages are never bypassed.

When I merged four feeds for January to June 2027, I got 462 unique events after removing 11 duplicates. A separate run of the public repository from a clean clone, for 1 January to 31 March 2027, wrote 313 events from 28 sources in the per-source table the tool prints: 19 had events in the window, 9 answered but had none in the window, none was unavailable.

Each event in the output file carries two reminders: 14 days before and 7 days before. I use the first to decide on travel and the second as a last call to register. Change them with `--reminders`.

## The bug that the tests caught

Duplicates are the hard part of merging calendars. The same event shows up on Luma, in the sheet and in a host feed. The obvious key for deduplication is the event URL.

That key is wrong for weekly series. A space that meets every Thursday often lists all of its sessions under one URL. URL dedup saw every Thursday with the same link and collapsed them into one event. You would have seen one Thursday in your calendar and missed the rest.

Tests caught it. The rule now is: when several rows in one run share one URL on different dates, the tool treats that URL as a series. Each date is kept, and a row counts as a duplicate only if the same URL already sits within one day of it. One-off events still dedupe by URL at any date, because organizers move dates.

A note on how the tests were made. The code was written with one coding model (Claude). The regression tests for the review fixes were written by a model from a different vendor (OpenAI Codex), so the author of a fix does not grade its own work. To check that those tests were real and not passing by accident, each fix was reverted one at a time, and at least one test failed for every reverted fix. The repository has 113 tests.

If you write your own calendar merger, check the series case first.

## Three windows in Q1 2027

From the merged calendar of 21 December, these are the windows I looked at:

- **26 to 29 January:** 41 events.
- **9 to 12 February:** 22 events. DeveloperWeek runs 9 to 11 February. TreeHacks, the Stanford student hackathon, starts on 12 February.
- **23 to 26 March:** AI Council, LangChain Interrupt and YC W27 Demo Day (listed for 24 March) fall in the same week. I did not count this window.

The counts come from that one merge. Sources change daily, so your own run will give different numbers. Not every event is in San Francisco itself, and some are open only to students or invited guests. Check the event pages for dates, place and admission before you book anything.

JPM Healthcare week, 11 to 14 January, is also heavy, but it is mostly health and biotech. If you work on AI for health it matters. Otherwise you can skip it.

If you can make only one trip per month, these three windows are one way to choose: late January for volume, the second week of February for conferences, the fourth week of March for demo day and AI Council. A count says nothing about which events fit your goals; the skill has a ranking step for that.

## How to use

The repository is [github.com/tonydzi/bay-area-ai-events](https://github.com/tonydzi/bay-area-ai-events), MIT license. It needs Python 3.9 or newer, the standard library only, no API keys and no logins.

```sh
git clone https://github.com/tonydzi/bay-area-ai-events
cd bay-area-ai-events
python run.py --from 2027-01-01 --to 2027-03-31 --out events.ics
```

Then in Google Calendar create a new calendar and import `events.ics` into it (Settings, Import & export, Import). A separate calendar lets you hide or remove the whole batch in one click.

If you work with a coding agent, the same tool installs as an agent skill:

- Any agent, with the skills CLI: `npx skills add tonydzi/bay-area-ai-events`
- Claude Code plugin: `/plugin install bay-area-ai-events --marketplace tonydzi/bay-area-ai-events`
- Gemini CLI extension: `gemini extensions install https://github.com/tonydzi/bay-area-ai-events`
- Codex or manual: clone the repository and copy `skills/bay-area-ai-events` into the skills folder your agent reads. The skill calls `run.py`, so the agent needs the repository too.

Then you can ask your agent for "AI events in SF the week of 9 February" and get the file back.

## What it does not do

It does not register you for events. It does not know about invite-only dinners that never appear on any public list. It reads public sources only, and its output is as good as those sources. Three of the web endpoints are undocumented and can change without notice; a dead source does not stop the run and is reported by name. If a host changes a date, run it again and re-import: event IDs are stable, so a re-import is meant to update entries and not duplicate them. I have not tested that in every calendar client. One known tradeoff: a one-off event that moves to a new date gets a new ID, and the old copy stays in your calendar until you delete it.

## Add a source you know

The tool is only as complete as its list of sources. If you run a meetup, a hacker house calendar or a community feed that is missing, open an issue or a pull request in the [repository](https://github.com/tonydzi/bay-area-ai-events) with the link. A calendar URL or a feed is enough. Corrections to wrong dates are welcome too.

Built by Anton Dziatkovskii, Palo Alto AI Research Lab.
