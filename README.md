# claude-vibecheck

**Did Claude get dumber, or was it you?** Stop arguing, measure it.

Claude Code already keeps a transcript of every session on your disk. `claude-vibecheck` reads them, compares the last few days against *your own* baseline and gives you a verdict plus a card you can post.

![Example card](assets/example-card.png)

- **One file, no dependencies.** Plain Python 3.9+, standard library only.
- **Local only.** Nothing is uploaded. It reads `~/.claude/projects` and writes one SVG.
- **Your baseline, not someone else's.** Every number is compared with how Claude normally behaves *for you*.

## Run it

```bash
curl -O https://raw.githubusercontent.com/Fylexxy/claude-vibecheck/main/claude_vibecheck.py
python claude_vibecheck.py
```

```
Claude is off lately
3 of 4 signals worse than your normal.

  Tool errors                       3% -> 4%        +25%  <- worse
  You hit Stop                      2% -> 4%        +64%  <- worse
  Tool calls per request          16.0 -> 10.9      -32%
  Output tokens per reply        1,221 -> 1,092     -11%  <- worse

Card written to vibecheck.svg
```

Options:

| Flag | Default | What it does |
|---|---|---|
| `--days N` | `7` | Size of the recent window. Everything before it is the baseline. |
| `--out FILE` | `vibecheck.svg` | Where the card goes. |
| `--projects DIR` | `~/.claude/projects` | Where your Claude Code logs live. |

## What it measures

| Signal | Worse when | Why it matters |
|---|---|---|
| Tool errors | goes up | Share of tool calls that came back as an error: wrong paths, broken commands, failed edits. |
| You hit Stop | goes up | How often you interrupted Claude per request. You only stop it when it goes off track. |
| Tool calls per request | goes up | More flailing for the same kind of ask. |
| Output tokens per reply | goes down | Shorter, lazier answers. |

A signal counts as worse once it moves at least 10% in the bad direction. Three or more worse signals means "Claude is off lately". Zero means "Claude is fine. It was you."

## Honest limits

- It compares you with yourself. If your tasks got harder this week, the numbers move too.
- You need some history. With only a few days of logs the baseline is thin.
- It reads Claude Code's local log format, which is not a public API and can change.

## Share yours

Post your card with **#claudevibecheck**. The more cards there are, the clearer the picture of whether a regression is real or just a bad day.

## Development

```bash
python test_vibecheck.py
```

PRs welcome, especially new signals that are cheap to compute from the logs.

## License

MIT
