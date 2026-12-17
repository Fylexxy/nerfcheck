import json
from datetime import date, timedelta

import claude_vibecheck as v

TODAY = date(2026, 12, 17)


def session(day, model, prompts=6, tools_per_prompt=1, errors=0, tokens=100, interrupts=0):
    """Fake JSONL lines for one session on one day."""
    ts = f"{day.isoformat()}T12:00:00"
    lines = []
    for i in range(prompts):
        lines.append(json.dumps({"type": "user", "timestamp": ts, "message": {"content": f"task {i}"}}))
        mid = f"{day}-{model}-{i}"
        # one message split over two lines with repeated usage: must count once
        lines.append(json.dumps({"type": "assistant", "timestamp": ts, "message": {
            "id": mid, "model": model, "usage": {"output_tokens": tokens},
            "content": [{"type": "tool_use"}] * tools_per_prompt}}))
        lines.append(json.dumps({"type": "assistant", "timestamp": ts, "message": {
            "id": mid, "model": model, "usage": {"output_tokens": tokens},
            "content": [{"type": "text", "text": "ok"}]}}))
        res = [{"type": "tool_result", "is_error": j < errors} for j in range(tools_per_prompt)]
        lines.append(json.dumps({"type": "user", "timestamp": ts, "message": {"content": res}}))
    for _ in range(interrupts):
        lines.append(json.dumps({"type": "user", "timestamp": ts,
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


def test_dedup_and_counts():
    d = TODAY - timedelta(days=20)
    days = build([(d, "opus", {"prompts": 2, "tokens": 100})])
    b = days[(d, "opus")]
    assert b["replies"] == 2 and b["out_tokens"] == 200 and b["prompts"] == 2


def test_real_regression_is_flagged():
    # stable, slightly noisy baseline; recent week has 4x more tool errors
    spec = [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": k % 2}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": 2 + k % 2, "interrupts": 2}) for k in range(0, 7)]
    rep = v.compare(build(spec), 7, "opus", today=TODAY)
    r = rows(rep)
    assert rep["enough"]
    assert r["tool_error_rate"]["bad"] and r["interrupt_rate"]["bad"]
    assert v.verdict(rep)[0] == "Claude is off lately"


def test_noise_is_not_flagged():
    # same distribution before and after: no verdict of regression
    spec = [(TODAY - timedelta(days=k), "opus", {"tools_per_prompt": 4, "errors": k % 3}) for k in range(0, 21)]
    rep = v.compare(build(spec), 7, "opus", today=TODAY)
    assert not any(r["bad"] for r in rep["rows"])
    assert v.verdict(rep)[0] == "Claude is fine. It was you."


def test_model_switch_does_not_fake_regression():
    # baseline all opus, recent all sonnet with more errors: per-model compare must not mix them
    spec = [(TODAY - timedelta(days=k), "opus", {"errors": 0}) for k in range(8, 22)]
    spec += [(TODAY - timedelta(days=k), "sonnet", {"errors": 1}) for k in range(0, 7)]
    days = build(spec)
    assert not v.compare(days, 7, "sonnet", today=TODAY)["enough"]  # sonnet has no baseline
    assert v.compare(days, 7, None, today=TODAY)["enough"]           # 'all' mixes on request


def test_not_enough_data():
    rep = v.compare(build([(TODAY, "opus", {})]), 7, "opus", today=TODAY)
    assert v.verdict(rep)[0] == "Not enough data yet"
    assert not any(r["bad"] for r in rep["rows"])


def test_welch():
    assert v.welch_t([1], [1, 2]) is None
    assert v.welch_t([5, 5], [1, 1]) == float("inf")
    assert abs(v.welch_t([3, 4, 5], [1, 2, 3])) > 1


def test_card():
    spec = [(TODAY - timedelta(days=k), "opus", {"errors": k % 2}) for k in range(0, 21)]
    svg = v.card_svg(v.compare(build(spec), 7, "opus", today=TODAY))
    assert svg.startswith("<svg") and "<polyline" in svg and "opus" in svg


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
