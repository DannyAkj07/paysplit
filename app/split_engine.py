from dataclasses import dataclass


@dataclass
class Allocation:
    rule_id: object
    requested_kobo: int
    allocated_kobo: int
    status: str


def plan_split(salary_kobo, rules):
    remaining = salary_kobo
    results = []

    for rule in sorted(rules, key=lambda r: (r.priority, r.created_at)):
        if rule.method == "percentage":
            requested = salary_kobo * rule.value // 10_000
        else:
            requested = rule.value

        if requested == 0:
            allocated, status = 0, "skipped_too_small"
        elif requested > remaining:
            allocated, status = 0, "skipped_insufficient_funds"
        else:
            allocated, status = requested, "planned"

        remaining -= allocated
        results.append(Allocation(rule.id, requested, allocated, status))

    return results, remaining
