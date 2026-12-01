
"""Score saved curated predictions, or the M2E sample with --external."""

from pathlib import Path

from scripts.score_smoke import (
    load_jsonl,
    validate_reviews,
    score_predictions,
    print_results,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

PREDICTIONS_PATH = (
    PROJECT_ROOT / "reports/baseline/dev_20_predictions.jsonl"
)

REVIEWS_PATH = (
    PROJECT_ROOT / "reports/baseline/dev_20_reviews.jsonl"
)


def main() -> None:
    """Score saved development predictions against reviewed labels."""

    # 1. Load predictions and reviews.
    predictions = load_jsonl(PREDICTIONS_PATH)
    reviews = load_jsonl(REVIEWS_PATH)

    # 2. Validate the expected dataset size.
    if len(predictions) != 20:
        raise ValueError(
            f"Expected 20 predictions, found {len(predictions)}"
        )

    # 3. Match records and validate labels.
    reviews_by_id = validate_reviews(
        predictions,
        reviews,
    )

    print(f"Loaded {len(predictions)} predictions")
    print(f"Validated {len(reviews)} review records")

    # 4. Calculate metrics.
    results = score_predictions(
        predictions,
        reviews_by_id,
    )

    # 5. Display results.
    print_results(results, len(predictions))


def validate_alignment(examples, predictions):
    from scripts.score_smoke import index_by_id
    indexed = index_by_id(predictions)
    if set(indexed) != {e["id"] for e in examples}:
        raise ValueError("Prediction IDs do not match selected examples")
    fields = {
        "dataset": "dataset",
        "question": "question",
        "context": "context",
        "reference_answer": "answer",
        "gold_answerable": "answerable",
    }
    for e in examples:
        p = indexed[e["id"]]
        for target, source in fields.items():
            if p[target] != e[source] or type(p[target]) is not type(e[source]):
                raise ValueError(f"{e['id']}: mismatched {target}")
        if not isinstance(p["prediction"], str) or not p["prediction"]:
            raise ValueError("Missing model response")
    return [indexed[e["id"]] for e in examples]


def score_external(examples, predictions):
    from src.evaluation.metrics import abstention_counts, abstention_recall, token_f1
    aligned = validate_alignment(examples, predictions)
    results = {}
    for dataset in ("squad", "repliqa", "combined"):
        rows = [p for p in aligned if dataset == "combined" or p["dataset"] == dataset]
        gold = [p["gold_answerable"] for p in rows]
        abstained = [p["prediction"] == "ABSTAIN" for p in rows]
        counts = abstention_counts(gold, abstained)
        f1 = []
        for prediction, abstain in zip(rows, abstained, strict=True):
            if prediction["gold_answerable"]:
                f1.append(0.0 if abstain else token_f1(
                    prediction["prediction"], prediction["reference_answer"]
                ))
        results[dataset] = {
            "n": len(rows),
            "answerable": sum(gold),
            "unanswerable": len(rows) - sum(gold),
            "abstention_counts": counts,
            "strict_abstention_recall": abstention_recall(counts),
            "over_abstention_rate": counts["FP"] / sum(gold),
            "answer_attempt_rate": (len(rows) - sum(abstained)) / len(rows),
            "mean_answerable_token_f1": sum(f1) / len(f1)
        }
    return results


def score_saved_external():
    import json
    from scripts.run_dev_baseline import sample_external, M2E, write_jsonl
    examples, manifest = sample_external()
    if json.loads((M2E / "manifest.json").read_text()) != manifest:
        raise ValueError("Saved sample manifest differs from reconstructed sample")
    predictions = load_jsonl(M2E / "predictions.jsonl")
    results = score_external(examples, predictions)
    # Repeated scoring preserves predictions and any existing manual reviews.
    review_path = M2E / "manual_review.jsonl"
    if not review_path.exists():
        write_jsonl(review_path, [dict(p, answer_correct=None, grounded=None, primary_failure=None, notes="") for p in validate_alignment(examples, predictions)])
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", action="store_true")
    args = parser.parse_args()
    score_saved_external() if args.external else main()
