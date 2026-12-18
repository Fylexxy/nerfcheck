# nerfcheck

## Kurzüberblick

Python-CLI zur lokalen Auswertung von Claude-Code-Sitzungen. Die CLI vergleicht Sitzungen nach Modell und kann Zeitfenster oder zwei Modelle gegenüberstellen. Die Auswertung schreibt eine SVG-Karte.

- **Benutzung.** Mit Python 3.10 oder neuer im Projektordner `python nerfcheck.py` ausführen. Optionen zeigt `python nerfcheck.py --help`.
- **Build und Prüfung.** Kein Build nötig. `python test_nerfcheck.py` startet die Tests.
- **Status.** Nutzbare CLI und Claude-Code-Plugin. Die Auswertung hängt vom lokalen Logformat ab.

[![test](https://github.com/Fylexxy/nerfcheck/actions/workflows/test.yml/badge.svg)](https://github.com/Fylexxy/nerfcheck/actions/workflows/test.yml)

**Did Claude get dumber, or was it you?** Stop arguing. Measure it.

*Independent open-source tool. Not made by or affiliated with Anthropic.*

Claude Code already keeps a transcript of every session on your disk. `nerfcheck` reads those transcripts and compares the last few days with *your own* baseline, one model at a time. It only calls a change real when it is bigger than your normal day-to-day swings. You get a verdict and a card you can post.

![Example card](assets/example-card.png)

- **One file, no dependencies.** Plain Python 3.10+, standard library only. Tested on Linux, macOS and Windows.
- **Local only.** Nothing is uploaded. It reads `~/.claude/projects` and writes a card.
- **No false alarms.** It compares one model at a time and filters out normal noise. It leaves out tool calls that you or a hook blocked, and it does not count Claude's thinking, so a lower effort setting doesn't look like a regression. If there is too little data, it says so instead of guessing.
- **Peak-hour check.** `--peak` tests the classic claim that Claude gets worse while the US is at work.
- **New model vs. old model.** `--vs` compares two models on your own sessions. When Opus 5.6 lands, you can check whether it is an upgrade *for you*.

## Waiting for Opus 5.6?

It isn't out yet, and Anthropic hasn't announced a date (as of December 18, 2026). But your Opus 5.5 sessions are already on your disk, so you have something to compare it with from day one. Once you have used 5.6 for a few days, run:

```
/nerfcheck --vs opus-5-5
```

You get UPGRADE, DOWNGRADE or ABOUT THE SAME, measured on your own work instead of someone else's benchmark. It works for any two models in your logs.

## Run it

**As a Claude Code command:**

```
/plugin install nerfcheck --marketplace Fylexxy/nerfcheck
```

Then type `/nerfcheck` in any session, `/nerfcheck --days 3`, or `/nerfcheck --peak`. The card is saved to your Pictures folder.

**Or as a plain script:**

```bash
curl -O https://raw.githubusercontent.com/Fylexxy/nerfcheck/main/nerfcheck.py
python nerfcheck.py
```

```
  ✅  NOT NERFED
      Claude is fine. It was you.

  last 7 days vs. your usual (claude-opus-5-5):

    NORMAL   Mistakes             3% of tool calls failed, usually 3%
    NORMAL   Times you hit Stop   4% of requests you stopped, usually 2%
    NORMAL   Steps per task       10.8 tool calls per request, usually 16.1
    NORMAL   Answer length        792 tokens per answer, usually 897

  NORMAL = the usual day-to-day ups and downs. Only WORSE means Claude really changed.

  Also used: claude-haiku-5-5. Check one with --model NAME.
  Skipped 25 tool calls that you or a hook blocked. Not Claude's fault.
  9 Claude Code updates in the last 30 days, newest 2.1.351 on Dec 17.
  Card: nerfcheck.png
```

Look at "Times you hit Stop": it doubled, from 2% to 4%. A simple before/after check would call that a nerf, and version 0.1 of this tool did exactly that on these logs. But this number jumps around that much from day to day anyway, so it is NORMAL. Telling a real change from a bad day is the whole point of this tool.

| Flag | Default | What it does |
|---|---|---|
| `--days N` | `7` | Size of the recent window. Everything before it is the baseline. With `--peak`: how many days to look at (default `30`). |
| `--peak` | off | Compare US peak hours (14:00 to 22:00 UTC) with off-peak hours, instead of recent vs. baseline. |
| `--model NAME` | most used lately | Which model to check. `--model all` mixes them. |
| `--vs MODEL` | off | Compare two models instead: the one you use most lately (or `--model`) against this one. Example: `--vs opus-5-5`. |
| `--out FILE` | `nerfcheck.png` | The card. Ends in `.svg` to skip the PNG. |
| `--projects DIR` | `~/.claude/projects` | Where your Claude Code logs live. |

The PNG is rendered with Chrome, Edge or Chromium in headless mode if one is installed. To use a different browser, set `NERFCHECK_BROWSER`. Without one you still get the SVG.

## What it measures

| Signal | Worse when | Why it matters |
|---|---|---|
| Mistakes | goes up | Share of tool calls that came back as an error: wrong paths, broken commands, failed edits. Calls you denied or a hook blocked are left out. |
| Times you hit Stop | goes up | How often you interrupted Claude per request. You only stop it when it goes off track. |
| Steps per task | goes up | Tool calls per request. More flailing for the same kind of ask. |
| Answer length | goes down | Tokens per answer. Shorter, lazier answers. Thinking tokens are left out, because they follow your effort setting. |

**How a change counts as real.** Each session counts under the model that wrote most of its replies. For each signal, the tool compares the daily values of the recent window with the daily values of the baseline (Welch's t-test). It only counts days with at least 5 requests. A change is real when it moves at least 10% **and** stands out from your normal day-to-day swing (|t| ≥ 2). NORMAL means within the usual ups and downs, WORSE and BETTER mean a real change. On the card those numbers turn red or green. One WORSE gives "SLIGHTLY OFF", two or more give "NERFED", none gives "NOT NERFED". A verdict also needs at least 30 requests on each side and 3 baseline days.

**Peak hours.** With `--peak`, each request counts as peak (14:00 to 22:00 UTC, US working hours on the East Coast in winter) or off-peak. The same test then compares the daily values of both sides.

![Peak-hour card](assets/example-peak.png)

**Comparing models.** `--vs` uses the same test on two models instead of two time periods, over all your logs (or the last `--days N`). Two or more signs give UPGRADE or DOWNGRADE, one gives SLIGHTLY BETTER or SLIGHTLY WORSE. Otherwise it is MIXED BAG or ABOUT THE SAME. Both models need at least 30 requests.

## Honest limits

- With `--vs`, the two models may have done different kinds of work. If you use the small one for small jobs, that shows up in the numbers.
- It compares you with yourself. If your tasks got much harder this week, the numbers move too.
- It is a heuristic, not a lab benchmark. Treat a red card as "worth a look", not as proof.
- In peak mode, your own habits shift too: what you work on in the evening may differ from your morning work.
- It reads Claude Code's local log format, which is not a public API and can change.

## Share yours

Post your card with **#nerfcheck**. The more cards there are, the clearer it gets whether a regression is real or just one person's bad day.

## Development

```bash
python test_nerfcheck.py
```

PRs welcome, especially new signals that are cheap to compute from the logs.

## License

MIT
