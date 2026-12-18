import json
from datetime import date, timedelta

import nerfcheck as v

TODAY = date(2026, 12, 17)


def session(day, model, prompts=6, tools_per_prompt=1, errors=0, tokens=100, thinking=0,
            interrupts=0, blocked=0, hour=10, version="2.1.0"):
    """Fake JSONL lines for one session on one day. hour is UTC."""
    ts = f"{day.isoformat()}T{hour:02d}:00:00Z"
    base = {"timestamp": ts, "version": version}
    lines = []
    for i in range(prompts):
        lines.append(json.dumps({**base, "type": "user", "message": {"content": f"task {i}"}}))
        mid = f"{day}-{model}-{hour}-{i}"
        usage = {"output_tokens": tokens + thinking, "output_tokens_details": {"thinking_tokens": thinking}}
        # one message split over two lines with repeated usage: must count once
        lines.append(json.dumps({**base, "type": "assistant", "message": {
            "id": mid, "model": model, "usage": usage, "content": [{"type": "tool_use"}] * tools_per_prompt}}))
        lines.append(json.dumps({**base, "type": "assistant", "message": {
            "id": mid, "model": model, "usage": usage, "content": [{"type": "text", "text": "ok"}]}}))
        res = [{"type": "tool_result", "is_error": j < errors, "content": "Exit code 1"} for j in range(tools_per_prompt)]
        lines.append(json.dumps({**base, "type": "user", "message": {"content": res}}))
    for _ in range(blocked):
        lines.append(json.dumps({**base, "type": "user", "message": {"content": [{
            "type": "tool_result", "is_error": True,
            "content": [{"type": "text", "text": "The user doesn't want to proceed with this tool use."}]}]}}))
    for _ in range(interrupts):
        lines.append(json.dumps({**base, "type": "user",
                                 "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}))
    lines.append("{broken json")
    return lines


def build(spec):
    days = {}
    for n, (day, model, kw) in enumerate(spec):
        v.scan_lines(session(day, model, **kw), days, f"s{n}")
    return days


def rows(rep):
    return {r["key"]: r for r in rep["rows"]}


def merged(days, d):
    return v.merge(b for (dd, _, _), b in days.items() if dd == d)


def test_dedup_thinking_and_blocked():
    d = TODAY - timedelta(days=20)
    b = merged(build([(d, "opus", {"prompts": 2, "tokens": 100, "thinking": 900, "blocked": 3, "errors": 1})]), d)
    assert b["replies"] == 2 and b["answer_tokens"] == 200 and b["prompts"] == 2
    assert b["blocked"] == 3 and b["tool_results"] == 2 and b["tool_errors"] == 2  # denials left out


def test_real_regression_is_flagged():
    spec = [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": k % 2, "interrupts": k % 2}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": 2 + k % 2, "interrupts": 3}) for k in range(0, 7)]
    rep = v.compare(build(spec), 7, "opus", today=TODAY)
    r = rows(rep)
    assert rep["enough"]
    assert r["tool_error_rate"]["bad"] and r["interrupt_rate"]["bad"]
    assert v.verdict(rep)[0] == "NERFED"


def test_blocked_calls_do_not_fake_regression():
    spec = [(TODAY - timedelta(days=k), "opus", {"errors": k % 2}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "opus", {"errors": k % 2, "blocked": 5}) for k in range(0, 7)]
    assert not rows(v.compare(build(spec), 7, "opus", today=TODAY))["tool_error_rate"]["bad"]


def test_effort_change_does_not_fake_shorter_answers():
    spec = [(TODAY - timedelta(days=k), "opus", {"thinking": 2000}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "opus", {"thinking": 0}) for k in range(0, 7)]
    assert not rows(v.compare(build(spec), 7, "opus", today=TODAY))["answer_tokens_per_reply"]["bad"]


def test_noise_is_not_flagged():
    spec = [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": k % 3}) for k in range(0, 21)]
    rep = v.compare(build(spec), 7, "opus", today=TODAY)
    assert not any(r["bad"] for r in rep["rows"])
    assert v.verdict(rep)[0] == "NOT NERFED"


def test_model_switch_does_not_fake_regression():
    spec = [(TODAY - timedelta(days=k), "opus", {"errors": 0}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "sonnet", {"errors": 1}) for k in range(0, 7)]
    days = build(spec)
    assert not v.compare(days, 7, "sonnet", today=TODAY)["enough"]  # sonnet has no baseline
    assert v.compare(days, 7, None, today=TODAY)["enough"]           # 'all' mixes on request


def test_not_enough_data():
    rep = v.compare(build([(TODAY, "opus", {})]), 7, "opus", today=TODAY)
    assert v.verdict(rep)[0] == "TOO EARLY TO TELL"
    assert not any(r["bad"] for r in rep["rows"])


def test_version_markers():
    spec = [(TODAY - timedelta(days=k), "opus", {"version": "2.1.0" if k > 5 else "2.1.1"}) for k in range(0, 12)]
    rep = v.compare(build(spec), 7, "opus", today=TODAY)
    assert rep["updates"] == [(v.SPARK_DAYS - 1 - 5, "2.1.1")]
    assert "Claude Code update" in v.card_svg(rep)


def test_peak_hours():
    spec = []
    for k in range(0, 14):
        d = TODAY - timedelta(days=k)
        spec.append((d, "opus", {"hour": 9, "errors": k % 2}))               # off-peak
        spec.append((d, "opus", {"hour": 16, "errors": 3 + k % 2}))          # US peak: more errors
    rep = v.compare_peak(build(spec), 30, "opus", today=TODAY)
    assert rep["enough"] and rows(rep)["tool_error_rate"]["bad"]
    assert v.verdict(rep)[0] in ("SMALL RUSH-HOUR DIP", "RUSH-HOUR NERF")
    assert "US rush hour" in v.card_svg(rep)


def test_compare_models():
    def run(new_errors, old_errors, new_stops=0, old_stops=0):
        spec = [(TODAY - timedelta(days=k), "claude-old", {"tools_per_prompt": 4, "errors": old_errors + k % 2, "interrupts": old_stops}) for k in range(8, 22)]
        spec += [(TODAY - timedelta(days=k), "claude-new", {"tools_per_prompt": 4, "errors": new_errors + k % 2, "interrupts": new_stops}) for k in range(0, 7)]
        return v.compare_models(build(spec), "claude-new", "claude-old", today=TODAY)
    assert v.verdict(run(0, 2))[0] == "SLIGHTLY BETTER"
    assert v.verdict(run(2, 0))[0] == "SLIGHTLY WORSE"
    assert v.verdict(run(0, 2, 0, 3))[0] == "UPGRADE"
    assert v.verdict(run(2, 0, 3, 0))[0] == "DOWNGRADE"
    assert v.verdict(run(2, 0, 0, 3))[0] == "MIXED BAG"
    same = run(1, 1)
    assert v.verdict(same)[0] == "ABOUT THE SAME"
    assert "SAME" in v.card_svg(same) and "claude-old" in v.card_svg(same)
    few = v.compare_models(build([(TODAY, "claude-new", {}), (TODAY, "claude-old", {})]), "claude-new", "claude-old", today=TODAY)
    assert v.verdict(few)[0] == "TOO EARLY TO TELL"
    assert all(v.status(r, few) == "UNCLEAR" for r in few["rows"])


def test_find_model():
    days = build([(TODAY, "claude-old", {})])
    assert v.find_model(days, "old") == v.find_model(days, "claude-old") == "claude-old"
    try:
        v.find_model(days, "opus-9")
    except SystemExit as e:
        assert "claude-old" in str(e)
    else:
        raise AssertionError("unknown model must not pass silently")


def test_welch():
    assert v.welch_t([1], [1, 2]) is None
    assert v.welch_t([5, 5], [1, 1]) == float("inf")
    assert abs(v.welch_t([3, 4, 5], [1, 2, 3]) or 0) > 1


def test_card():
    spec = [(TODAY - timedelta(days=k), "opus", {"errors": k % 2}) for k in range(0, 21)]
    svg = v.card_svg(v.compare(build(spec), 7, "opus", today=TODAY))
    assert svg.startswith("<svg") and "<polyline" in svg and "opus" in svg


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
