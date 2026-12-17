# claude-vibecheck

[![test](https://github.com/Fylexxy/claude-vibecheck/actions/workflows/test.yml/badge.svg)](https://github.com/Fylexxy/claude-vibecheck/actions/workflows/test.yml)

**Did Claude get dumber, or was it you?** Stop arguing. Measure it.

Claude Code already keeps a transcript of every session on your disk. `claude-vibecheck` reads those transcripts and compares the last few days with *your own* baseline, one model at a time. It only calls a change real when it is bigger than your normal day-to-day swings. You get a verdict and a card you can post.

![Example card](assets/example-card.png)

- **One file, no dependencies.** Plain Python 3.10+, standard library only. Tested on Linux, macOS and Windows.
- **Local only.** Nothing is uploaded. It reads `~/.claude/projects` and writes a card.
- **No false alarms.** It compares one model at a time and filters out normal noise. If there is too little data, it says so instead of guessing.

## Run it

**As a Claude Code command:**

```
/plugin install vibecheck --marketplace Fylexxy/claude-vibecheck
```

Then type `/vibecheck` in any session, or `/vibecheck --days 3`.

**Or as a plain script:**

```bash
curl -O https://raw.githubusercontent.com/Fylexxy/claude-vibecheck/main/claude_vibecheck.py
python claude_vibecheck.py
```

```
Claude is fine. It was you.
Nothing moved beyond your normal day-to-day swing.

  Tool errors                       3% -> 4%          +26%  (noise)
  You hit Stop                      2% -> 4%          +62%  (noise)
  Tool calls per request          16.1 -> 10.9        -33%  (noise)
  Output tokens per reply        1,216 -> 1,089       -10%  (noise)

Model: claude-opus-5-5  (also used: claude-haiku-5-5; pick with --model, mix with --model all)
Card written to vibecheck.png (and vibecheck.svg)
```

A naive before/after comparison of these exact numbers says "3 of 4 signals worse". With the day-to-day swing taken into account, all four moves are noise. That gap is the whole point of this tool.

| Flag | Default | What it does |
|---|---|---|
| `--days N` | `7` | Size of the recent window. Everything before it is the baseline. |
| `--model NAME` | most used lately | Which model to check. `--model all` mixes them. |
| `--out FILE` | `vibecheck.png` | The card. Ends in `.svg` to skip the PNG. |
| `--projects DIR` | `~/.claude/projects` | Where your Claude Code logs live. |

The PNG is rendered with Chrome, Edge or Chromium in headless mode if one is installed. To use a different browser, set `VIBECHECK_BROWSER`. Without one you still get the SVG.

## What it measures

| Signal | Worse when | Why it matters |
|---|---|---|
| Tool errors | goes up | Share of tool calls that came back as an error: wrong paths, broken commands, failed edits. |
| You hit Stop | goes up | How often you interrupted Claude per request. You only stop it when it goes off track. |
| Tool calls per request | goes up | More flailing for the same kind of ask. |
| Output tokens per reply | goes down | Shorter, lazier answers. |

**How a change counts as real.** Each session counts under the model that wrote most of its replies. For each signal, the tool compares the daily values of the recent window with the daily values of the baseline (Welch's t-test). It only counts days with at least 5 requests. A change is real when it moves at least 10% **and** stands out from your normal day-to-day swing (|t| ≥ 2). On the card, gray means noise, red means worse and green means better. With two or more red signals the verdict is "Claude is off lately". A verdict also needs at least 30 requests on each side and 3 baseline days.

The small charts on the card show the last 30 days. The shaded part is the recent window.

## Honest limits

- It compares you with yourself. If your tasks got much harder this week, the numbers move too.
- It is a heuristic, not a lab benchmark. Treat a red card as "worth a look", not as proof.
- It reads Claude Code's local log format, which is not a public API and can change.

## Share yours

Post your card with **#claudevibecheck**. The more cards there are, the clearer it gets whether a regression is real or just one person's bad day.

## Development

```bash
python test_vibecheck.py
```

PRs welcome, especially new signals that are cheap to compute from the logs.

## License

MIT
