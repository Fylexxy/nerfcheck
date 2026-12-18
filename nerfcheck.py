#!/usr/bin/env python3
"""nerfcheck: Did Claude get dumber, or was it you? Measured from your own local logs.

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

__version__ = "0.5.0"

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
    ("tool_error_rate", "Mistakes", True),
    ("interrupt_rate", "Times you hit Stop", True),
    ("tools_per_prompt", "Steps per task", True),
    ("answer_tokens_per_reply", "Answer length", False),
]
DESCRIBE = {
    "tool_error_rate": "of tool calls failed",
    "interrupt_rate": "of requests you stopped",
    "tools_per_prompt": "tool calls per request",
    "answer_tokens_per_reply": "tokens per answer",
}
RED, GREEN, YELLOW, GRAY = "#e5484d", "#3fb950", "#f5a524", "#8a887f"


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


def compare_models(days, model, other, span=None, today=None):
    """One model vs. another on your own logs, e.g. a new release vs. the one before it."""
    today = today or date.today()
    start = today - timedelta(days=span - 1) if span else date.min
    pick = lambda m: {d: b for d, b in by_day(days, m).items() if start <= d <= today}
    rep = contrast(pick(model), pick(other))
    rep.update(mode="vs", model=model, other=other, window=span, spark_cut=0, updates=[])
    return rep


def find_model(days, name):
    """Accept 'claude-opus-5-5' or 'opus-5-5'. Exits with the known names when there is no match."""
    known = sorted({m for _, m, _ in days if m != "unknown"})
    for m in (name, f"claude-{name}"):
        if m in known:
            return m
    sys.exit(f"No sessions with model '{name}' in your logs. Found: {', '.join(known) or 'none'}")


def verdict(rep):
    """-> (headline, one plain sentence, color)."""
    if not rep["enough"]:
        return ("TOO EARLY TO TELL",
                f"Use Claude a few more days, then check again. Have {rep['a_prompts']} and "
                f"{rep['b_prompts']} requests, need {MIN_WINDOW_PROMPTS} each.", GRAY)
    bad = sum(r["bad"] for r in rep["rows"])
    n = len(rep["rows"])
    if rep["mode"] == "vs":
        good = sum(r["real"] and not r["bad"] for r in rep["rows"])
        if bad and good:
            return "MIXED BAG", f"Better on {good} of {n} signs, worse on {bad}, compared with {rep['other']}.", YELLOW
        if bad:
            return ("DOWNGRADE" if bad >= 2 else "SLIGHTLY WORSE", f"Worse than {rep['other']} for you on {bad} of {n} signs.",
                    RED if bad >= 2 else YELLOW)
        if good:
            return "UPGRADE" if good >= 2 else "SLIGHTLY BETTER", f"Better than {rep['other']} for you on {good} of {n} signs.", GREEN
        return "ABOUT THE SAME", f"No real difference from {rep['other']} in your own sessions.", GRAY
    if rep["mode"] == "peak":
        if bad >= 2:
            return "RUSH-HOUR NERF", f"Claude is worse while the US is at work: {bad} of {n} signs.", RED
        if bad == 1:
            return "SMALL RUSH-HOUR DIP", "One sign is worse while the US is at work. The rest is normal.", YELLOW
        return "NO RUSH-HOUR NERF", "Claude works just as well while the US is at work.", GREEN
    if bad >= 2:
        return "NERFED", f"Claude really is worse lately: {bad} of {n} signs, more than the usual ups and downs.", RED
    if bad == 1:
        return "SLIGHTLY OFF", "One sign got worse, the rest is normal. Keep an eye on it.", YELLOW
    return "NOT NERFED", "Claude is fine. It was you.", GREEN


def status(r, rep):
    if not rep["enough"]:
        return "UNCLEAR"  # no verdict, so no all-clear either
    if r["change"] is None:
        return "N/A"
    return "WORSE" if r["bad"] else "BETTER" if r["real"] else "SAME" if rep["mode"] == "vs" else "NORMAL"


def detail(r, rep):
    """Plain sentence for one row, e.g. "4% of requests you stopped, usually 2%"."""
    now, before = fmt(r["key"], r["recent"]), fmt(r["key"], r["base"])
    if r["recent"] is None:
        return "no data yet"
    if rep["mode"] == "vs":
        return f"{now} {DESCRIBE[r['key']]}, {before} with {rep['other']}"
    return (f"{now} {DESCRIBE[r['key']]} at US rush hour, {before} otherwise" if rep["mode"] == "peak"
            else f"{now} {DESCRIBE[r['key']]}, usually {before}")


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


SX, SW = 700, 230  # sparkline column


def badge(cx, cy, color, kind):
    out = f'<circle cx="{cx}" cy="{cy}" r="50" fill="{color}"/>'
    if kind == "ok":
        return out + (f'<polyline points="{cx - 22},{cy + 2} {cx - 6},{cy + 18} {cx + 24},{cy - 16}" fill="none" '
                      'stroke="#141413" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>')
    mark = "?" if kind == "wait" else "!"
    return out + f'<text x="{cx}" y="{cy + 22}" fill="#141413" font-size="64" font-weight="800" text-anchor="middle">{mark}</text>'


def card_svg(rep):
    title, sub, vcolor = verdict(rep)
    peak = rep["mode"] == "peak"
    vs = rep["mode"] == "vs"
    kind = "wait" if not rep["enough"] else "ok" if vs and vcolor == GRAY else "ok" if vcolor == GREEN else "warn"
    scope = (f"{rep['model']} vs. {rep['other']}" if vs else f"US rush hour vs. rest of day · last {rep['window']} days · {rep['model']}" if peak
             else f"last {rep['window']} days vs. your usual · {rep['model']}")
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">',
           '<rect width="1200" height="630" fill="#141413"/>',
           f'<rect width="1200" height="8" fill="{vcolor}"/>',
           '<g font-family="Segoe UI, Helvetica, Arial, sans-serif">',
           '<text x="70" y="72" fill="#d97757" font-size="26" font-weight="800">nerfcheck</text>',
           f'<text x="1130" y="72" fill="#8a887f" font-size="20" text-anchor="end">{escape(scope)}</text>',
           badge(120, 170, vcolor, kind),
           f'<text x="200" y="190" fill="{vcolor}" font-size="76" font-weight="800">{escape(title)}</text>',
           f'<text x="202" y="236" fill="#faf9f5" font-size="28">{escape(sub)}</text>']
    if not peak and not vs:
        out.append(f'<text x="{SX}" y="292" fill="#6b6a66" font-size="17">last {SPARK_DAYS} days'
                   + (' · thin lines = Claude Code updates' if rep["updates"] else "") + '</text>')
        for i, _ in rep["updates"]:
            x = SX + SW * i / (SPARK_DAYS - 1)
            out.append(f'<line x1="{x:.1f}" y1="304" x2="{x:.1f}" y2="550" stroke="#d97757" stroke-width="1.5" opacity="0.3"/>')
    y = 340
    for r in rep["rows"]:
        st = status(r, rep)
        color = {"WORSE": RED, "BETTER": GREEN}.get(st, GRAY)
        out += [f'<circle cx="82" cy="{y - 9}" r="9" fill="{color}"/>',
                f'<text x="106" y="{y}" fill="#faf9f5" font-size="28" font-weight="600">{escape(r["label"])}</text>',
                f'<text x="106" y="{y + 28}" fill="#b0aea5" font-size="20">{escape(detail(r, rep))}</text>']
        if not peak and not vs:
            out.append(sparkline(r["spark"], SX, y - 22, SW, 40, rep["spark_cut"], color))
        out += [f'<rect x="980" y="{y - 26}" width="150" height="40" rx="20" fill="{color}" fill-opacity="0.15" stroke="{color}" stroke-width="2"/>',
                f'<text x="1055" y="{y + 2}" fill="{color}" font-size="20" font-weight="800" text-anchor="middle" letter-spacing="1.5">{st}</text>']
        y += 62
    legend = ("SAME = no real difference between the two" if vs
              else "NORMAL = usual ups and downs · only WORSE means Claude really changed")
    out += [f'<text x="70" y="600" fill="#6b6a66" font-size="19">{legend} · '
            'measured on my own logs · #nerfcheck</text>',
            '</g></svg>']
    return "\n".join(out)


def find_browser():
    env = os.environ.get("NERFCHECK_BROWSER")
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
    ap.add_argument("--vs", metavar="MODEL", help="compare two models on your logs: --model (default: most used lately) against this one")
    ap.add_argument("--out", default="nerfcheck.png", help="card file, .png or .svg (default nerfcheck.png)")
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"), help="Claude Code log folder")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # emoji: Windows pipes default to cp1252
    if a.vs and (a.peak or a.model == "all"):
        ap.error("--vs compares two single models, without --peak or --model all")
    span = a.days if a.days is not None else 30 if a.peak else 7
    if span < 1:
        ap.error("--days must be at least 1")
    if not Path(a.projects).is_dir():
        sys.exit(f"No Claude Code logs found at {a.projects}")

    days = scan(a.projects)
    usage = model_usage(days, date.today() - timedelta(days=span - 1))
    if a.model == "all":
        model = None
    elif a.model:
        model = find_model(days, a.model)
    else:
        model = usage.most_common(1)[0][0] if usage else None
    if a.vs:
        other = find_model(days, a.vs)
        if model is None or other == model:
            sys.exit(f"Nothing to compare: pick a second model with --model, different from {other}.")
        rep = compare_models(days, model, other, a.days)
    else:
        rep = compare_peak(days, span, model) if a.peak else compare(days, span, model)

    title, sub, color = verdict(rep)
    icon = "⏳" if not rep["enough"] else {RED: "🔴", YELLOW: "🟡", GREEN: "✅"}.get(color, "🤝")
    what = "at US rush hour vs. the rest of the day" if a.peak else f"last {span} days vs. your usual"
    if a.vs:
        what = f"compared with {rep['other']}, " + (f"last {a.days} days" if a.days else "all your logs")
    print(f"\n  {icon}  {title}\n      {sub}\n\n  {what} ({rep['model']}):\n")
    for r in rep["rows"]:
        print(f"    {status(r, rep):<8} {r['label']:<20} {detail(r, rep)}")
    if a.vs:
        print("\n  SAME = no real difference between the two models. Different tasks can shift these numbers too.\n")
    else:
        print("\n  NORMAL = the usual day-to-day ups and downs. Only WORSE means Claude really changed.\n")
    others = [m for m in usage if m != model]
    if model and others:
        print(f"  Also used: {', '.join(others)}. Check one with --model NAME.")
    if rep["blocked"]:
        print(f"  Skipped {rep['blocked']} tool calls that you or a hook blocked. Not Claude's fault.")
    if rep["updates"]:
        print(f"  {len(rep['updates'])} Claude Code updates in the last {SPARK_DAYS} days, "
              f"newest {rep['updates'][-1][1]}. They show as thin lines on the card.")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    svg = out.with_suffix(".svg")
    svg.write_text(card_svg(rep), encoding="utf-8")
    if out.suffix.lower() == ".svg":
        print(f"  Card: {svg}")
    elif svg_to_png(svg, out):
        print(f"  Card: {out}")
    else:
        print(f"  Card: {svg}. For a PNG, install Chrome, Edge or Chromium, or set NERFCHECK_BROWSER.")


if __name__ == "__main__":
    main()
