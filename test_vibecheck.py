import json
from collections import defaultdict
from datetime import date

import claude_vibecheck as v


def line(**d):
    return json.dumps(d)


def test_scan_and_compare():
    old, new = "2026-12-01T10:00:00Z", "2026-12-16T10:00:00Z"
    lines = [
        line(type="user", timestamp=old, message={"content": "fix the bug"}),
        # one assistant message split over two lines: usage must count once
        line(type="assistant", timestamp=old, message={"id": "m1", "usage": {"output_tokens": 100},
             "content": [{"type": "tool_use"}]}),
        line(type="assistant", timestamp=old, message={"id": "m1", "usage": {"output_tokens": 100},
             "content": [{"type": "text", "text": "ok"}]}),
        line(type="user", timestamp=old, message={"content": [{"type": "tool_result", "is_error": False}]}),
        line(type="user", timestamp=new, message={"content": "again"}),
        line(type="assistant", timestamp=new, message={"id": "m2", "usage": {"output_tokens": 50},
             "content": [{"type": "tool_use"}, {"type": "tool_use"}]}),
        line(type="user", timestamp=new, message={"content": [{"type": "tool_result", "is_error": True},
                                                              {"type": "tool_result", "is_error": False}]}),
        line(type="user", timestamp=new, message={"content": [{"type": "text", "text": "[Request interrupted by user]"}]}),
        "{broken json",
    ]
    days = defaultdict(v.new_day)
    v.scan_lines(lines, days, "s1")
    recent, base, rows = v.compare(days, 7, today=date(2026, 12, 17))
    r = {x["key"]: x for x in rows}
    assert base["out_tokens_per_reply"] == 100
    assert base["tool_error_rate"] == 0 and recent["tool_error_rate"] == 0.5
    assert r["tool_error_rate"]["change"] is None  # baseline 0, no ratio possible
    assert r["tools_per_prompt"]["base"] == 1 and r["tools_per_prompt"]["recent"] == 2
    assert r["tools_per_prompt"]["bad"] and r["interrupt_rate"]["recent"] == 1
    assert "<svg" in v.card_svg(recent, base, rows, 7)


if __name__ == "__main__":
    test_scan_and_compare()
    print("ok")
