---
description: Did Claude get dumber, or was it you? Compares recent Claude Code sessions with your own baseline and writes a shareable card. Optional args, e.g. --days 3 or --model all.
---

Run claude-vibecheck on the user's local Claude Code logs and report the result.

1. Run this, passing the user's arguments through:

```bash
for p in python3 python; do "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && PY="$p" && break; done
[ -n "$PY" ] || { echo "claude-vibecheck needs Python 3.10 or newer"; exit 1; }
"$PY" "${CLAUDE_PLUGIN_ROOT}/claude_vibecheck.py" --out "$HOME/claude-vibecheck.png" $ARGUMENTS
```

2. Show the verdict and the four signals as printed. Say in one sentence what the biggest real change was, or that everything is within normal noise.
3. Give the path of the card so the user can open or post it. Do not upload or post it yourself.
