from collections import Counter


def consensus(readings):
    if len(readings) != 3 or len(Counter(r["kwh"] for r in readings)) != 1:
        raise ValueError("Three consecutive readings must agree; retry next cycle")
    return readings[-1]


def check_progress(value, previous, now, rate, max_step):
    elapsed = now - previous["timestamp"]
    if elapsed < 0:
        raise ValueError("Clock moved backwards")
    delta = value - previous["kwh"]
    if delta < 0:
        raise ValueError("Counter decreased: rejected (no automatic reset)")
    # Two kWh allowance covers integer quantization and near-immediate retries.
    allowed = min(max_step, rate * elapsed / 3600 + 2)
    if delta > allowed:
        raise ValueError(f"Counter increase {delta} kWh exceeds limit {allowed:.1f}")

