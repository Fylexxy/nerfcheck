---
description: Did Claude get dumber, or was it you? Compares recent Claude Code sessions with your own baseline and writes a shareable card. Args, e.g. --days 3, --model all, or --peak to compare US peak hours with off-peak.
---

Run claude-vibecheck on the user's local Claude Code logs and report the result.

1. Run this, passing the user's arguments through:

```bash
for p in python3 python; do "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && PY="$p" && break; done
[ -n "$PY" ] || { echo "claude-vibecheck needs Python 3.10 or newer"; exit 1; }
OUT_DIR="$HOME/Pictures"; [ -d "$OUT_DIR" ] || OUT_DIR="$HOME"
"$PY" "${CLAUDE_PLUGIN_ROOT}/claude_vibecheck.py" --out "$OUT_DIR/claude-vibecheck.png" $ARGUMENTS
```

2. Show the verdict and the four signals as printed. Say in one sentence what the biggest real change was, or that everything is within normal noise.
3. Give the path of the card so the user can open or post it. Do not upload or post it yourself.
