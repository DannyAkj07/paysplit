from types import SimpleNamespace

from app.split_engine import plan_split


def rule(number, method, value):
    return SimpleNamespace(
        id=number, method=method, value=value,
        priority=number, created_at=number,
    )


def test_brief_example():
    rules = [
        rule(1, "percentage", 1000),
        rule(2, "fixed", 10_000_000),
        rule(3, "fixed", 5_000_000),
        rule(4, "fixed", 20_000_000),
    ]
    results, remaining = plan_split(60_000_000, rules)
    assert [r.allocated_kobo for r in results] == [
        6_000_000, 10_000_000, 5_000_000, 20_000_000
    ]
    assert remaining == 19_000_000


def test_skips_unaffordable_rule_and_continues():
    rules = [rule(1, "fixed", 80), rule(2, "fixed", 50),
             rule(3, "fixed", 20)]
    results, remaining = plan_split(100, rules)
    assert [r.allocated_kobo for r in results] == [80, 0, 20]
    assert remaining == 0


def test_percentage_rounds_down():
    results, remaining = plan_split(100, [rule(1, "percentage", 3333)])
    assert results[0].allocated_kobo == 33
    assert remaining == 67