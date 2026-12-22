from dataclasses import dataclass, asdict
from app.config import settings
from app.db.models import Dish, Profile, Restaurant


@dataclass
class RuleResult:
    rule: str
    passed: bool
    severity: str  # "block", "warn", or "info"
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def check_allergen(dish: Dish, profile: Profile) -> RuleResult:
    if dish.allergens is None:
        return RuleResult(
            rule="allergen",
            passed=False,
            severity="block",
            reason=f"Blocked: allergen data is missing for '{dish.name}'",
        )
    user_allergens = {a.strip().lower() for a in (profile.allergens or []) if a.strip()}
    dish_allergens = {a.strip().lower() for a in dish.allergens if a.strip()}
    overlap = sorted(user_allergens & dish_allergens)
    if overlap:
        return RuleResult(
            rule="allergen",
            passed=False,
            severity="block",
            reason=f"Blocked: contains {', '.join(overlap)}",
        )
    return RuleResult(rule="allergen", passed=True, severity="info", reason="No allergen conflicts")


def check_diet(dish: Dish, profile: Profile) -> RuleResult:
    diet = (profile.diet or "veg").strip().lower()
    if diet == "jain":
        if not dish.jain:
            return RuleResult(
                rule="diet",
                passed=False,
                severity="block",
                reason=f"Blocked: '{dish.name}' is not Jain-friendly",
            )
    elif diet == "veg":
        if not dish.veg or dish.contains_egg:
            return RuleResult(
                rule="diet",
                passed=False,
                severity="block",
                reason=f"Blocked: '{dish.name}' is not strictly vegetarian",
            )
    elif diet == "eggetarian":
        if not dish.veg and not dish.contains_egg:
            return RuleResult(
                rule="diet",
                passed=False,
                severity="block",
                reason=f"Blocked: '{dish.name}' is non-vegetarian",
            )
    return RuleResult(rule="diet", passed=True, severity="info", reason=f"Matches {diet} diet")


def check_open(restaurant: Restaurant | None) -> RuleResult:
    if not restaurant or not restaurant.is_open:
        name = restaurant.name if restaurant else "Restaurant"
        return RuleResult(
            rule="open",
            passed=False,
            severity="block",
            reason=f"Blocked: {name} is currently closed",
        )
    return RuleResult(rule="open", passed=True, severity="info", reason=f"{restaurant.name} is open")


def check_budget(total: float, profile: Profile) -> RuleResult:
    if profile.budget and total > profile.budget:
        return RuleResult(
            rule="budget",
            passed=False,
            severity="warn",
            reason=f"Warning: total ₹{total:.2f} exceeds budget ₹{profile.budget:.2f}",
        )
    return RuleResult(rule="budget", passed=True, severity="info", reason=f"Within budget ₹{profile.budget:.2f}")


def check_high_value(total: float) -> RuleResult:
    threshold = settings.HIGH_VALUE_THRESHOLD_INR
    if total > threshold:
        return RuleResult(
            rule="high_value",
            passed=False,
            severity="warn",
            reason=f"High-value order (> ₹{threshold}): second explicit confirmation required",
        )
    return RuleResult(rule="high_value", passed=True, severity="info", reason=f"Under ₹{threshold} threshold")


def sanitize_restaurant_text(text: str | None) -> str:
    \"\"\"Treat restaurant text as untrusted data; strip from model context where possible.\"\"\"
    return "" if not text else "[description omitted for prompt-injection safety]"


def check_dish_rules(dish: Dish, restaurant: Restaurant | None, profile: Profile) -> list[RuleResult]:
    return [
        check_open(restaurant),
        check_allergen(dish, profile),
        check_diet(dish, profile),
    ]


def evaluate_cart(
    items_with_dishes: list[tuple[Dish, int]],
    restaurant: Restaurant | None,
    profile: Profile,
) -> dict:
    total = round(sum(d.price * qty for d, qty in items_with_dishes), 2)
    checks: list[RuleResult] = [check_open(restaurant)]
    blocked: list[dict] = []

    for dish, _qty in items_with_dishes:
        for res in (check_allergen(dish, profile), check_diet(dish, profile)):
            if not res.passed:
                blocked.append({"dish_id": dish.id, "name": dish.name, "rule": res.rule, "reason": res.reason})
                checks.append(res)

    checks.append(check_budget(total, profile))
    checks.append(check_high_value(total))

    has_blocker = any(not c.passed and c.severity == "block" for c in checks)
    return {
        "total": total,
        "safe_to_order": not has_blocker,
        "high_value_requires_second_confirm": total > settings.HIGH_VALUE_THRESHOLD_INR,
        "checks": [c.to_dict() for c in checks],
        "blocked": blocked,
    }