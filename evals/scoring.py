"""Score answers with code, not with a model grading a model. Statistics are paired because systems answer the same questions."""
import random
from math import comb


def close(value, gold):
    """Within 1%, or equal after rounding to the precision the reference is printed at."""
    unit = 0.01 if gold["kind"] == "percent" else 1
    target = gold["value"] * unit
    half_step = gold.get("half_step", 0) if gold["kind"] == "usd" else 0.5 * 10 ** -gold["decimals"] * unit
    if gold["kind"] == "usd":
        value, target = abs(value), abs(target)  # cash outflows are printed with either sign
    return abs(value - target) <= max(0.01 * abs(target), half_step) + 1e-12


def is_scale_error(value, gold):
    return bool(value) and any(close(value * s, gold) for s in (1e-9, 1e-6, 1e-3, 0.01, 100, 1e3, 1e6, 1e9))


def grade(pred, target):
    """correct | wrong | wrong_scale | abstained. `target` None means the corpus cannot answer the question."""
    if pred["status"] == "abstained":
        return "correct" if target is None else "abstained"
    if target is None:
        return "wrong"
    if target["type"] == "yesno":
        return "correct" if pred["verdict"] == target["value"] else "wrong"
    if pred["value"] is None:
        return "wrong"
    if close(pred["value"], target):
        return "correct"
    return "wrong_scale" if is_scale_error(pred["value"], target) else "wrong"


def bootstrap(values, n=5000, seed=7):
    """Mean with a 95% percentile interval."""
    if not values:
        return (float("nan"),) * 3
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return sum(values) / len(values), means[int(0.025 * n)], means[int(0.975 * n) - 1]


def mcnemar(a, b):
    """Exact two-sided p-value on the questions where exactly one system is right."""
    wins, losses = sum(x and not y for x, y in zip(a, b, strict=True)), sum(y and not x for x, y in zip(a, b, strict=True))
    n = wins + losses
    p = 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)
    return wins, losses, p
