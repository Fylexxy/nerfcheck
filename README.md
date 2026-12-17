# nerfcheck

[![test](https://github.com/Fylexxy/nerfcheck/actions/workflows/test.yml/badge.svg)](https://github.com/Fylexxy/nerfcheck/actions/workflows/test.yml)

**Did Claude get dumber, or was it you?** Stop arguing. Measure it.

*Independent open-source tool. Not made by or affiliated with Anthropic.*

Claude Code already keeps a transcript of every session on your disk. `nerfcheck` reads those transcripts and compares the last few days with *your own* baseline, one model at a time. It only calls a change real when it is bigger than your normal day-to-day swings. You get a verdict and a card you can post.

![Example card](assets/example-card.png)

- **One file, no dependencies.** Plain Python 3.10+, standard library only. Tested on Linux, macOS and Windows.
- **Local only.** Nothing is uploaded. It reads `~/.claude/projects` and writes a card.
- **No false alarms.** It compares one model at a time and filters out normal noise. It leaves out tool calls that you or a hook blocked, and it does not count Claude's thinking, so a lower effort setting doesn't look like a regression. If there is too little data, it says so instead of guessing.
- **Peak-hour check.** `--peak` tests the classic claim that Claude gets worse while the US is at work.
- **Update markers.** The trend lines show every Claude Code update, so you can see whether a drop began with a release.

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
Claude is fine. It was you.
Nothing moved beyond your normal day-to-day swing.

  Tool errors                       3% -> 3%          +10%  (noise)
  You hit Stop                      2% -> 4%          +62%  (noise)
  Tool calls per request          16.1 -> 10.9        -32%  (noise)
  Answer tokens per reply          897 -> 798         -11%  (noise)

Model: claude-opus-5-5  (also used: claude-haiku-5-5; pick with --model, mix with --model all)
Left out 25 tool calls you or a hook blocked; those are not Claude's errors.
Claude Code updates: 2.1.337 on Dec 09, 2.1.341 on Dec 10, 2.1.345 on Dec 12, 2.1.347 on Dec 15
Card written to nerfcheck.png (and nerfcheck.svg)
```

A naive before/after comparison of these numbers says "3 of 4 signals worse". That is exactly what version 0.1 of this tool said about the same logs. With the day-to-day swing taken into account, all four moves are noise. That gap is the whole point of this tool.

| Flag | Default | What it does |
|---|---|---|
| `--days N` | `7` | Size of the recent window. Everything before it is the baseline. With `--peak`: how many days to look at (default `30`). |
| `--peak` | off | Compare US peak hours (14:00 to 22:00 UTC) with off-peak hours, instead of recent vs. baseline. |
| `--model NAME` | most used lately | Which model to check. `--model all` mixes them. |
| `--out FILE` | `nerfcheck.png` | The card. Ends in `.svg` to skip the PNG. |
| `--projects DIR` | `~/.claude/projects` | Where your Claude Code logs live. |

The PNG is rendered with Chrome, Edge or Chromium in headless mode if one is installed. To use a different browser, set `NERFCHECK_BROWSER`. Without one you still get the SVG.

## What it measures

| Signal | Worse when | Why it matters |
|---|---|---|
| Tool errors | goes up | Share of tool calls that came back as an error: wrong paths, broken commands, failed edits. Calls you denied or a hook blocked are left out. |
| You hit Stop | goes up | How often you interrupted Claude per request. You only stop it when it goes off track. |
| Tool calls per request | goes up | More flailing for the same kind of ask. |
| Answer tokens per reply | goes down | Shorter, lazier answers. Thinking tokens are left out, because they follow your effort setting. |

**How a change counts as real.** Each session counts under the model that wrote most of its replies. For each signal, the tool compares the daily values of the recent window with the daily values of the baseline (Welch's t-test). It only counts days with at least 5 requests. A change is real when it moves at least 10% **and** stands out from your normal day-to-day swing (|t| ≥ 2). On the card, gray means noise, red means worse and green means better. With two or more red signals the verdict is "Claude is off lately". A verdict also needs at least 30 requests on each side and 3 baseline days.

The small charts on the card show the last 30 days. The shaded part is the recent window, and the thin orange lines mark Claude Code updates.

**Peak hours.** With `--peak`, each request counts as peak (14:00 to 22:00 UTC, US working hours on the East Coast in winter) or off-peak. The same test then compares the daily values of both sides.

![Peak-hour card](assets/example-peak.png)

## Honest limits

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
