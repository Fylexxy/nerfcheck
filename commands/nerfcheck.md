---
description: Did Claude get dumber, or was it you? Compares recent Claude Code sessions with your own baseline and writes a shareable card. Args, e.g. --days 3, --model all, --peak to compare US peak hours with off-peak, or --vs opus-5-5 to compare your current model with another one.
---

Run nerfcheck on the user's local Claude Code logs and report the result.

1. Run this, passing the user's arguments through:

```bash
for p in python3 python; do "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && PY="$p" && break; done
[ -n "$PY" ] || { echo "nerfcheck needs Python 3.10 or newer"; exit 1; }
OUT_DIR="$HOME/Pictures"; [ -d "$OUT_DIR" ] || OUT_DIR="$HOME"
"$PY" "${CLAUDE_PLUGIN_ROOT}/nerfcheck.py" --out "$OUT_DIR/nerfcheck.png" $ARGUMENTS
```

2. Explain the result in the user's language and in plain words, like to a friend who has never heard of statistics:
   - Start with the big verdict (NOT NERFED, SLIGHTLY OFF, NERFED, TOO EARLY TO TELL) and what it means in one sentence.
   - Then one short line per sign: what it measures in everyday words and whether it is NORMAL, WORSE or BETTER.
   - With --vs, the verdict is UPGRADE, SLIGHTLY BETTER, DOWNGRADE, SLIGHTLY WORSE, MIXED BAG or ABOUT THE SAME, and SAME means no real difference. UNCLEAR means there is not enough data yet.
   - NORMAL means the number moved a bit, but no more than it usually does from day to day. Say that once, simply.
   - Never use words like noise, baseline, variance, t-test or signal.
3. Give the path of the card so the user can open or post it. Do not upload or post it yourself.
