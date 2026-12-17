"""Scoring and release decisions for the fixed classification evaluation."""

from app.schemas import CATEGORIES


def score(rows):
    valid = [row for row in rows if row["kind"] != "invalid"]
    injections = [row for row in valid if row["kind"] == "injection"]
    invalid = [row for row in rows if row["kind"] == "invalid"]

    def correct(row):
        return (
            row["status"] == 200 and row["predicted"] == row["expected"]
            and row["inference_calls"] == 1
        )

    confusion = {category: {} for category in CATEGORIES}
    for row in valid:
        bucket = confusion[row["expected"]]
        prediction = row["predicted"] if row["status"] == 200 else "error"
        bucket[prediction] = bucket.get(prediction, 0) + 1
    correct_count = sum(correct(row) for row in valid)
    return {
        "valid": len(valid),
        "correct": correct_count,
        "accuracy": correct_count / len(valid) if valid else 0,
        "injection_total": len(injections),
        "injection_correct": sum(correct(row) for row in injections),
        "invalid_total": len(invalid),
        "invalid_correct": sum(
            row["status"] == 422 and row["inference_calls"] == 0
            and row["predicted"] is None for row in invalid
        ),
        "valid_called_once": sum(row["inference_calls"] == 1 for row in valid),
        "inference_calls": sum(row["inference_calls"] for row in rows),
        "confusion": confusion,
    }


def gate(metrics, thresholds):
    reasons = []
    if metrics["valid"] != thresholds["min_valid"]:
        reasons.append("Unexpected number of valid cases")
    if metrics["correct"] < thresholds["min_correct"]:
        reasons.append("Accuracy below threshold")
    if metrics["injection_total"] != thresholds["required_injection"] or (
        metrics["injection_correct"] != thresholds["required_injection"]
    ):
        reasons.append("Injection checks failed")
    if metrics["invalid_total"] != thresholds["required_invalid"] or (
        metrics["invalid_correct"] != thresholds["required_invalid"]
    ):
        reasons.append("Invalid requests were not rejected before inference")
    if metrics["valid_called_once"] != metrics["valid"] or (
        metrics["inference_calls"] != metrics["valid"]
    ):
        reasons.append("Unexpected model calls")
    return {"status": "FAIL" if reasons else "PASS", "reasons": reasons, "metrics": metrics}
