#!/usr/bin/env python3
"""claude-vibecheck: Did Claude get dumber, or was it you? Measured from your own local logs.

Reads Claude Code session logs (~/.claude/projects/**/*.jsonl), computes daily health
signals per model, compares the recent window against your own baseline, and only calls
a change real when it is bigger than your normal day-to-day swing. Can also compare
US peak hours with off-peak hours, and marks Claude Code updates on the trend lines.
Writes a shareable card (PNG when a Chrome/Edge/Chromium is installed, SVG always).

Stdlib only. Nothing leaves your machine.
"""
import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

__version__ = "0.3.0"

INTERRUPT = "[Request interrupted by user"
# Tool results that are errors because you or your setup said no, not because Claude failed.
BLOCKED = re.compile(r"doesn't want to proceed|permission for this \w+ was denied|was denied by|"
                     r"not in the allowed applications|hook error|blocked by (?:a |the )?hook", re.I)
PEAK_UTC_HOURS = range(14, 22)  # 9:00-17:00 US Eastern (winter), when US working hours load the servers
MIN_DAY_PROMPTS = 5      # a day with fewer requests is too noisy to count as a data point
MIN_WINDOW_PROMPTS = 30  # below this per side, no verdict
MIN_BASE_DAYS = 3
MIN_CHANGE = 0.10        # ignore moves smaller than 10%
MIN_T = 2.0              # Welch t threshold: change must beat normal daily swing
SPARK_DAYS = 30
INF = float("inf")

# key, label, higher_is_worse
METRICS = [
    ("tool_error_rate", "Tool errors", True),
    ("interrupt_rate", "You hit Stop", True),
    ("tools_per_prompt", "Tool calls per request", True),
    ("answer_tokens_per_reply", "Answer tokens per reply", False),
]


def new_bucket():
    return {"sessions": set(), "versions": Counter(), "prompts": 0, "interrupts": 0, "tool_calls": 0,
            "tool_results": 0, "tool_errors": 0, "blocked": 0, "replies": 0, "answer_tokens": 0}


def merge(buckets):
    t = new_bucket()
    for b in buckets:
        for k, v in b.items():
            if isinstance(v, set):
                t[k] |= v
            else:
                t[k] += v
    return t


def values(b):
    div = lambda x, y: x / y if y else None
    return {
        "tool_error_rate": div(b["tool_errors"], b["tool_results"]),
        "interrupt_rate": div(b["interrupts"], b["prompts"]),
        "tools_per_prompt": div(b["tool_calls"], b["prompts"]),
        "answer_tokens_per_reply": div(b["answer_tokens"], b["replies"]),
    }


def parse_ts(ts):
    """-> (local date, 'peak' | 'off') or None."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive: treat as local time
    slot = "peak" if dt.astimezone(timezone.utc).hour in PEAK_UTC_HOURS else "off"
    return dt.astimezone().date(), slot


def result_text(x):
    c = x.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(p.get("text", "")) for p in c if isinstance(p, dict))
    return ""


def scan_lines(lines, days, session_id):
    """Add one session file into days[(date, model, slot)]. The session counts under the model
    that wrote most of its replies, so switching models never mixes the numbers."""
    local = defaultdict(new_bucket)
    models = Counter()
    seen_msgs = set()  # one assistant message is split over several lines with repeated usage
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue  # partial line of a session still being written
        if not isinstance(d, dict) or d.get("type") not in ("user", "assistant"):
            continue
        when = parse_ts(d.get("timestamp"))
        if when is None:
            continue
        b = local[when]
        b["sessions"].add(session_id)
        if isinstance(d.get("version"), str):
            b["versions"][d["version"]] += 1
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        content = msg.get("content")
        blocks = [x for x in content if isinstance(x, dict)] if isinstance(content, list) else []

        if d["type"] == "assistant":
            b["tool_calls"] += sum(1 for x in blocks if x.get("type") == "tool_use")
            mid = msg.get("id")
            if mid and mid not in seen_msgs:
                seen_msgs.add(mid)
                b["replies"] += 1
                usage = msg.get("usage") or {}
                thinking = (usage.get("output_tokens_details") or {}).get("thinking_tokens") or 0
                # thinking excluded: it follows your effort setting, not Claude's quality
                b["answer_tokens"] += max((usage.get("output_tokens") or 0) - thinking, 0)
                model = msg.get("model")
                if isinstance(model, str) and model and not model.startswith("<"):
                    models[model] += 1
            continue

        results = [x for x in blocks if x.get("type") == "tool_result"]
        if results:
            for x in results:
                if x.get("is_error") is True and BLOCKED.search(result_text(x)):
                    b["blocked"] += 1  # your no, not Claude's mistake
                    continue
                b["tool_results"] += 1
                b["tool_errors"] += x.get("is_error") is True
            continue
        text = content if isinstance(content, str) else " ".join(
            str(x.get("text", "")) for x in blocks if x.get("type") == "text")
        if INTERRUPT in text:
            b["interrupts"] += 1
        elif text.strip() and not d.get("isMeta") and not d.get("isSidechain"):
            b["prompts"] += 1

    model = models.most_common(1)[0][0] if models else "unknown"
    for (day, slot), b in local.items():
        key = (day, model, slot)
        days[key] = merge([days[key], b]) if key in days else b


def scan(projects_dir):
    days = {}
    for f in Path(projects_dir).rglob("*.jsonl"):
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                scan_lines(fh, days, str(f))
        except OSError as e:
            print(f"skip {f}: {e}", file=sys.stderr)
    return days


def model_usage(days, since):
    c = Counter()
    for (d, m, _), b in days.items():
        if d >= since and m != "unknown":
            c[m] += b["prompts"]
    return c


def by_day(days, model, slot=None):
    out = defaultdict(new_bucket)
    for (d, m, s), b in days.items():
        if (model is None or m == model) and (slot is None or s == slot):
            out[d] = merge([out[d], b])
    return out


def version_changes(per_day):
    """[(date, version)] each time the most used Claude Code version of a day changes."""
    out, last = [], None
    for d in sorted(per_day):
        vs = per_day[d]["versions"]
        if not vs:
            continue
        v = vs.most_common(1)[0][0]
        if last is not None and v != last:
            out.append((d, v))
        last = v
    return out


def welch_t(a, b):
    """t statistic of mean(a) - mean(b). None when either side has under 2 points."""
    if len(a) < 2 or len(b) < 2:
        return None
    diff = statistics.mean(a) - statistics.mean(b)
    se = (statistics.variance(a) / len(a) + statistics.variance(b) / len(b)) ** 0.5
    if se == 0:
        return 0.0 if diff == 0 else INF if diff > 0 else -INF
    return diff / se


def contrast(a_days, b_days):
    """Compare side A (recent / peak) against side B (baseline / off-peak); both {date: bucket}."""
    a, b = merge(a_days.values()), merge(b_days.values())
    av, bv = values(a), values(b)
    solid = lambda ds: [x for x in ds.values() if x["prompts"] >= MIN_DAY_PROMPTS]
    a_solid, b_solid = solid(a_days), solid(b_days)
    enough = (a["prompts"] >= MIN_WINDOW_PROMPTS and b["prompts"] >= MIN_WINDOW_PROMPTS
              and len(b_solid) >= MIN_BASE_DAYS and len(a_solid) >= 2)
    rows = []
    for key, label, worse_up in METRICS:
        r, base = av[key], bv[key]
        if r is None or base is None:
            change = None
        elif base == 0:
            change = 0.0 if r == 0 else INF  # from zero to something: always a big move
        else:
            change = (r - base) / base
        daily = lambda xs: [v for v in (values(x)[key] for x in xs) if v is not None]
        t = welch_t(daily(a_solid), daily(b_solid))
        real = (enough and change is not None and t is not None and abs(change) >= MIN_CHANGE
                and abs(t) >= MIN_T and (t > 0) == (change > 0))
        rows.append({"key": key, "label": label, "recent": r, "base": base, "change": change, "t": t,
                     "real": real, "bad": real and (change > 0) == worse_up, "spark": []})
    return {"enough": enough, "rows": rows, "a_prompts": a["prompts"], "b_prompts": b["prompts"],
            "a_sessions": len(a["sessions"]), "b_days": len(b_solid), "blocked": a["blocked"] + b["blocked"]}


def compare(days, window, model=None, today=None):
    """Recent window vs. everything before it. model=None mixes all models."""
    today = today or date.today()
    cut = today - timedelta(days=window - 1)
    per_day = by_day(days, model)
    rep = contrast({d: b for d, b in per_day.items() if cut <= d <= today},
                   {d: b for d, b in per_day.items() if d < cut})
    spark_start = today - timedelta(days=SPARK_DAYS - 1)
    spark_days = [d for d in sorted(per_day) if spark_start <= d <= today and per_day[d]["prompts"] >= MIN_DAY_PROMPTS]
    for r in rep["rows"]:
        pts = [((d - spark_start).days, values(per_day[d])[r["key"]]) for d in spark_days]
        r["spark"] = [(x, v) for x, v in pts if v is not None]
    rep.update(mode="window", model=model or "all models", window=window,
               spark_cut=(cut - spark_start).days,
               updates=[((d - spark_start).days, v) for d, v in version_changes(per_day) if spark_start <= d <= today])
    return rep


def compare_peak(days, span, model=None, today=None):
    """US peak hours vs. off-peak hours over the last `span` days, same model."""
    today = today or date.today()
    start = today - timedelta(days=span - 1)
    pick = lambda slot: {d: b for d, b in by_day(days, model, slot).items() if start <= d <= today}
    rep = contrast(pick("peak"), pick("off"))
    rep.update(mode="peak", model=model or "all models", window=span, spark_cut=0, updates=[])
    return rep


def verdict(rep):
    if not rep["enough"]:
        return ("Not enough data yet",
                f"Need {MIN_WINDOW_PROMPTS}+ requests on each side and {MIN_BASE_DAYS}+ solid days. "
                f"Have {rep['a_prompts']} vs. {rep['b_prompts']} requests.")
    bad = sum(r["bad"] for r in rep["rows"])
    n = len(rep["rows"])
    if rep["mode"] == "peak":
        if bad >= 2:
            return "Claude is worse at US peak hours", f"{bad} of {n} signals worse while the US is at work."
        if bad == 1:
            return "Peak hours: one wobble", f"1 of {n} signals worse while the US is at work."
        return "No peak-hour slump", "Peak and off-peak hours look the same for you."
    if bad >= 2:
        return "Claude is off lately", f"{bad} of {n} signals worse than your normal day-to-day swing."
    if bad == 1:
        return "Mostly normal, one wobble", f"1 of {n} signals worse than your normal day-to-day swing."
    return "Claude is fine. It was you.", "Nothing moved beyond your normal day-to-day swing."


def fmt(key, v):
    if v is None:
        return "n/a"
    if key.endswith("rate"):
        return f"{v:.0%}" if v >= 0.01 or v == 0 else f"{v:.1%}"
    return f"{v:,.1f}" if v < 100 else f"{v:,.0f}"


def fmt_change(ch):
    return "n/a" if ch is None else "new" if ch == INF else f"{ch:+.0%}"


def sparkline(points, x0, y0, w, h, cut, color):
    if len(points) < 2:
        return ""
    vs = [v for _, v in points]
    lo, hi = min(vs), max(vs)
    span = (hi - lo) or 1
    sx = lambda i: x0 + w * i / (SPARK_DAYS - 1)
    sy = lambda v: y0 + h - h * (v - lo) / span
    pts = " ".join(f"{sx(i):.1f},{sy(v):.1f}" for i, v in points)
    shade = f'<rect x="{sx(cut):.1f}" y="{y0 - 4}" width="{x0 + w - sx(cut):.1f}" height="{h + 8}" fill="#faf9f5" opacity="0.06"/>'
    return shade + f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linejoin="round"/>'


SX, SW = 440, 180  # sparkline column


def card_svg(rep):
    title, sub = verdict(rep)
    peak = rep["mode"] == "peak"
    head = (f"claude-vibecheck · US peak vs. off-peak hours · last {rep['window']} days · {rep['model']}" if peak
            else f"claude-vibecheck · last {rep['window']} days vs. your baseline · {rep['model']}")
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">',
           '<rect width="1200" height="630" fill="#141413"/>',
           '<g font-family="Segoe UI, Helvetica, Arial, sans-serif">',
           f'<text x="70" y="92" fill="#d97757" font-size="24" font-weight="600">{escape(head)}</text>',
           f'<text x="70" y="168" fill="#faf9f5" font-size="56" font-weight="700">{escape(title)}</text>',
           f'<text x="70" y="214" fill="#b0aea5" font-size="24">{escape(sub)}</text>']
    if peak:
        out.append('<text x="660" y="272" fill="#6b6a66" font-size="18">off-peak → peak</text>')
    else:
        out.append(f'<text x="{SX}" y="272" fill="#6b6a66" font-size="18">last {SPARK_DAYS} days'
                   + (' · | = Claude Code update' if rep["updates"] else "") + '</text>')
        for i, _ in rep["updates"]:
            x = SX + SW * i / (SPARK_DAYS - 1)
            out.append(f'<line x1="{x:.1f}" y1="284" x2="{x:.1f}" y2="514" stroke="#d97757" stroke-width="1.5" opacity="0.3"/>')
    y = 320
    for r in rep["rows"]:
        ch = r["change"]
        color = "#e5484d" if r["bad"] else "#3fb950" if r["real"] else "#8a887f"
        mark = "–" if ch is None else ("▲" if ch > 0 else "▼")
        pct = "" if ch is None else " new" if ch == INF else f" {abs(ch):.0%}"
        out += [f'<text x="70" y="{y}" fill="#faf9f5" font-size="28">{escape(r["label"])}</text>',
                sparkline(r["spark"], SX, y - 30, SW, 34, rep["spark_cut"], color),
                f'<text x="660" y="{y}" fill="#b0aea5" font-size="28">{fmt(r["key"], r["base"])} → {fmt(r["key"], r["recent"])}</text>',
                f'<text x="1130" y="{y}" fill="{color}" font-size="28" font-weight="700" text-anchor="end">{mark}{pct}</text>']
        y += 62
    scope = (f"{rep['a_prompts']} peak / {rep['b_prompts']} off-peak requests" if peak
             else f"{rep['a_sessions']} sessions, {rep['a_prompts']} requests this window")
    out += [f'<text x="70" y="585" fill="#6b6a66" font-size="20">{scope} · gray = within normal noise · measured locally · #claudevibecheck</text>',
            '</g></svg>']
    return "\n".join(out)


def find_browser():
    env = os.environ.get("VIBECHECK_BROWSER")
    if env:
        return env if Path(env).exists() else shutil.which(env)
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    candidates = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    for root in filter(None, (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA"))):
        candidates += [os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
                       os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe")]
    return next((c for c in candidates if Path(c).exists()), None)


def svg_to_png(svg_path, png_path):
    """Render with a headless Chromium-family browser. Returns True on success."""
    browser = find_browser()
    if not browser:
        return False
    png_path = Path(png_path).resolve()
    png_path.unlink(missing_ok=True)  # so a stale card never passes as success
    with tempfile.TemporaryDirectory() as profile:  # own profile, so a running browser is untouched
        try:
            subprocess.run([browser, "--headless", "--disable-gpu", "--hide-scrollbars",
                            "--window-size=1200,630", f"--user-data-dir={profile}",
                            f"--screenshot={png_path}", Path(svg_path).resolve().as_uri()],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return png_path.exists() and png_path.stat().st_size > 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Did Claude get dumber, or was it you? Measured from your local Claude Code logs.")
    ap.add_argument("--days", type=int, help="recent window in days (default 7; with --peak: span, default 30)")
    ap.add_argument("--peak", action="store_true", help="compare US peak hours (14-22 UTC) with off-peak instead")
    ap.add_argument("--model", help="model to check (default: the one you used most lately), or 'all'")
    ap.add_argument("--out", default="vibecheck.png", help="card file, .png or .svg (default vibecheck.png)")
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"), help="Claude Code log folder")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    span = a.days or (30 if a.peak else 7)
    if span < 1:
        ap.error("--days must be at least 1")
    if not Path(a.projects).is_dir():
        sys.exit(f"No Claude Code logs found at {a.projects}")

    days = scan(a.projects)
    usage = model_usage(days, date.today() - timedelta(days=span - 1))
    if a.model == "all":
        model = None
    elif a.model:
        model = a.model
    else:
        model = usage.most_common(1)[0][0] if usage else None
    rep = compare_peak(days, span, model) if a.peak else compare(days, span, model)

    title, sub = verdict(rep)
    print(f"{title}\n{sub}\n")
    for r in rep["rows"]:
        note = "  <- worse" if r["bad"] else "  better" if r["real"] else "  (noise)" if r["change"] is not None else ""
        print(f"  {r['label']:<26}{fmt(r['key'], r['base']):>10} -> {fmt(r['key'], r['recent']):<10}{fmt_change(r['change']):>6}{note}")
    others = [m for m in usage if m != model]
    if model and others:
        print(f"\nModel: {rep['model']}  (also used: {', '.join(others)}; pick with --model, mix with --model all)")
    else:
        print(f"\nModel: {rep['model']}")
    if rep["blocked"]:
        print(f"Left out {rep['blocked']} tool calls you or a hook blocked; those are not Claude's errors.")
    if rep["updates"]:
        print("Claude Code updates: " + ", ".join(
            f"{v} on {(date.today() - timedelta(days=SPARK_DAYS - 1 - i)):%b %d}" for i, v in rep["updates"]))

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    svg = out.with_suffix(".svg")
    svg.write_text(card_svg(rep), encoding="utf-8")
    if out.suffix.lower() == ".svg":
        print(f"Card written to {svg}")
    elif svg_to_png(svg, out):
        print(f"Card written to {out} (and {svg})")
    else:
        print(f"Card written to {svg}. For a PNG, install Chrome, Edge or Chromium, or set VIBECHECK_BROWSER.")


if __name__ == "__main__":
    main()
