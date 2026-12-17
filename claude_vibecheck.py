#!/usr/bin/env python3
"""claude-vibecheck: Did Claude get dumber, or was it you? Measured from your own local logs.

Reads Claude Code session logs (~/.claude/projects/**/*.jsonl), computes a few daily
health metrics, compares the recent window against your own baseline and writes a
shareable SVG card. Stdlib only, nothing leaves your machine.

Usage: python claude_vibecheck.py [--days 7] [--out vibecheck.svg] [--projects DIR]
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

INTERRUPT = "[Request interrupted by user"

# name, label, higher_is_worse
METRICS = [
    ("tool_error_rate", "Tool errors", True),
    ("interrupt_rate", "You hit Stop", True),
    ("tools_per_prompt", "Tool calls per request", True),
    ("out_tokens_per_reply", "Output tokens per reply", False),
]


def new_day():
    return {"sessions": set(), "prompts": 0, "interrupts": 0, "tool_calls": 0,
            "tool_results": 0, "tool_errors": 0, "replies": 0, "out_tokens": 0}


def parse_ts(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date()
    except (AttributeError, ValueError):
        return None


def scan_lines(lines, days, session_id):
    """Add one session's JSONL lines into the per-day buckets."""
    seen_msgs = set()  # assistant messages are split into one line per block, usage repeats
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue  # partial line of a session still being written
        if d.get("type") not in ("user", "assistant"):
            continue
        day = parse_ts(d.get("timestamp"))
        if day is None:
            continue
        b = days[day]
        b["sessions"].add(session_id)
        msg = d.get("message") or {}
        content = msg.get("content")
        blocks = content if isinstance(content, list) else []

        if d["type"] == "assistant":
            b["tool_calls"] += sum(1 for x in blocks if isinstance(x, dict) and x.get("type") == "tool_use")
            mid = msg.get("id")
            if mid and mid not in seen_msgs:
                seen_msgs.add(mid)
                b["replies"] += 1
                b["out_tokens"] += (msg.get("usage") or {}).get("output_tokens") or 0
            continue

        # user line: either tool results or a human prompt
        results = [x for x in blocks if isinstance(x, dict) and x.get("type") == "tool_result"]
        if results:
            b["tool_results"] += len(results)
            b["tool_errors"] += sum(1 for x in results if x.get("is_error") is True)
            continue
        text = content if isinstance(content, str) else " ".join(
            x.get("text", "") for x in blocks if isinstance(x, dict) and x.get("type") == "text")
        if INTERRUPT in text:
            b["interrupts"] += 1
        elif text.strip() and not d.get("isMeta") and not d.get("isSidechain"):
            b["prompts"] += 1


def scan(projects_dir):
    days = defaultdict(new_day)
    for f in Path(projects_dir).rglob("*.jsonl"):
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                scan_lines(fh, days, f.stem)
        except OSError as e:
            print(f"skip {f}: {e}", file=sys.stderr)
    return days


def rates(buckets):
    t = new_day()
    for b in buckets:
        for k, v in b.items():
            if k == "sessions":
                t[k] |= v
            else:
                t[k] += v
    div = lambda a, b: a / b if b else None
    return {
        "sessions": len(t["sessions"]),
        "prompts": t["prompts"],
        "tool_error_rate": div(t["tool_errors"], t["tool_results"]),
        "interrupt_rate": div(t["interrupts"], t["prompts"]),
        "tools_per_prompt": div(t["tool_calls"], t["prompts"]),
        "out_tokens_per_reply": div(t["out_tokens"], t["replies"]),
    }


def compare(days, window, today=None):
    today = today or date.today()
    cut = today - timedelta(days=window - 1)
    recent = rates([b for d, b in days.items() if d >= cut])
    base = rates([b for d, b in days.items() if d < cut])
    rows = []
    for key, label, worse_up in METRICS:
        r, b = recent[key], base[key]
        change = (r - b) / b if r is not None and b else None
        rows.append({"key": key, "label": label, "recent": r, "base": b, "change": change,
                     "bad": change is not None and (change > 0) == worse_up and abs(change) >= 0.10})
    return recent, base, rows


def verdict(rows, base):
    if not base["prompts"]:
        return "Not enough history yet", "Use Claude Code a bit longer, then run again."
    known = [r for r in rows if r["change"] is not None]
    bad = sum(r["bad"] for r in known)
    if bad >= 3:
        return "Claude is off lately", f"{bad} of {len(known)} signals worse than your normal."
    if bad >= 1:
        return "Mostly normal, a few wobbles" if bad > 1 else "Mostly normal, one wobble", f"{bad} of {len(known)} signals worse than your normal."
    return "Claude is fine. It was you.", "No signal is worse than your own baseline."


def fmt(key, v):
    if v is None:
        return "n/a"
    return f"{v:.0%}" if key.endswith("rate") else f"{v:,.1f}" if v < 100 else f"{v:,.0f}"


def card_svg(recent, base, rows, window):
    title, sub = verdict(rows, base)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">',
           '<rect width="1200" height="630" fill="#141413"/>',
           '<g font-family="Segoe UI, Helvetica, Arial, sans-serif">',
           f'<text x="70" y="95" fill="#d97757" font-size="26" font-weight="600">claude-vibecheck · last {window} days vs. your baseline</text>',
           f'<text x="70" y="175" fill="#faf9f5" font-size="60" font-weight="700">{escape(title)}</text>',
           f'<text x="70" y="225" fill="#b0aea5" font-size="28">{escape(sub)}</text>']
    y = 320
    for r in rows:
        ch = r["change"]
        color = "#e5484d" if r["bad"] else "#3fb950" if ch is not None and abs(ch) >= 0.10 else "#b0aea5"
        arrow = "–" if ch is None else ("▲" if ch > 0 else "▼")
        pct = "" if ch is None else f" {abs(ch):.0%}"
        out += [f'<text x="70" y="{y}" fill="#faf9f5" font-size="30">{escape(r["label"])}</text>',
                f'<text x="640" y="{y}" fill="#b0aea5" font-size="30">{fmt(r["key"], r["base"])} → {fmt(r["key"], r["recent"])}</text>',
                f'<text x="1130" y="{y}" fill="{color}" font-size="30" font-weight="700" text-anchor="end">{arrow}{pct}</text>']
        y += 62
    out += [f'<text x="70" y="585" fill="#6b6a66" font-size="22">{recent["sessions"]} sessions, {recent["prompts"]} requests this window · measured locally, no data uploaded</text>',
            '</g></svg>']
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Did Claude get dumber, or was it you?")
    ap.add_argument("--days", type=int, default=7, help="recent window in days (default 7)")
    ap.add_argument("--out", default="vibecheck.svg", help="where to write the card")
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"))
    a = ap.parse_args()
    if a.days < 1:
        ap.error("--days must be at least 1")
    if not Path(a.projects).is_dir():
        sys.exit(f"No Claude Code logs found at {a.projects}")
    recent, base, rows = compare(scan(a.projects), a.days)
    title, sub = verdict(rows, base)
    print(f"{title}\n{sub}\n")
    for r in rows:
        ch = "n/a" if r["change"] is None else f"{r['change']:+.0%}"
        print(f"  {r['label']:<26}{fmt(r['key'], r['base']):>10} -> {fmt(r['key'], r['recent']):<10}{ch}{'  <- worse' if r['bad'] else ''}")
    Path(a.out).write_text(card_svg(recent, base, rows, a.days), encoding="utf-8")
    print(f"\nCard written to {a.out}")


if __name__ == "__main__":
    main()
