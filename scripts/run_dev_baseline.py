
"""Run the curated baseline, or the M2E external sample with --external."""

import json
import argparse
import hashlib
import random
import unicodedata

from scripts.score_smoke import load_jsonl
from pathlib import Path

from src.inference.qwen import (
    MODEL_NAME,
    generate_answer,
    load_qwen,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATASET_PATH = (
    PROJECT_ROOT / "data/eval/curated_v4/squad_dev.jsonl"
)

OUTPUT_PATH = (
    PROJECT_ROOT / "reports/baseline/dev_20_predictions.jsonl"
)

MAX_NEW_TOKENS = 128


def load_examples() -> list[dict]:
    """Load and validate the 20 development examples."""

    with DATASET_PATH.open("r", encoding="utf-8") as file:
        examples = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    if len(examples) != 20:
        raise ValueError(
            f"Expected 20 examples, found {len(examples)}"
        )

    ids = [example["id"] for example in examples]

    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate example IDs found")

    answerable = sum(
        example["answerable"] is True
        for example in examples
    )

    unanswerable = sum(
        example["answerable"] is False
        for example in examples
    )

    if answerable != 10 or unanswerable != 10:
        raise ValueError(
            "Expected 10 answerable and 10 unanswerable examples"
        )

    return examples


def main() -> None:
    """Generate and save the complete development baseline."""

    if OUTPUT_PATH.exists():
        raise FileExistsError(
            f"Output already exists: {OUTPUT_PATH}"
        )

    examples = load_examples()

    print(f"Loaded {len(examples)} development examples")
    print(f"Loading {MODEL_NAME}...")

    # Load the model only once.
    tokenizer, model = load_qwen()

    predictions = []

    for index, example in enumerate(examples, start=1):
        print("\n" + "=" * 70)
        print(f"EXAMPLE {index}/{len(examples)}")
        print("=" * 70)

        print("\nCONTEXT:")
        print(example["context"])

        print("\nQUESTION:")
        print(example["question"])

        # Ground-truth labels are NOT passed to Qwen.
        response = generate_answer(
            model=model,
            tokenizer=tokenizer,
            context=example["context"],
            question=example["question"],
            max_new_tokens=MAX_NEW_TOKENS,
        )

        print("\nQWEN RESPONSE:")
        print(response)

        print("\nREFERENCE:")
        print(example["answer"])

        print("\nANSWERABLE:")
        print(example["answerable"])

        predictions.append({
            "example_id": example["id"],
            "context": example["context"],
            "question": example["question"],
            "reference_answer": example["answer"],
            "gold_answerable": example["answerable"],
            "prediction": response,
            "model": MODEL_NAME,
            "enable_thinking": False,
            "do_sample": False,
            "max_new_tokens": MAX_NEW_TOKENS,
        })

    # Save results without overwriting an earlier experiment.
    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with OUTPUT_PATH.open("x", encoding="utf-8") as file:
        for record in predictions:
            file.write(
                json.dumps(record, ensure_ascii=False) + "\n"
            )

    print("\n" + "=" * 70)
    print("DEVELOPMENT BASELINE COMPLETE")
    print("=" * 70)

    print(f"Total predictions: {len(predictions)}")
    print(f"Saved to: {OUTPUT_PATH}")


EXTERNAL = PROJECT_ROOT / "data/eval/external/lavi2026_v1"
M2E = PROJECT_ROOT / "reports/baseline/m2e"
M2E_MODEL_REVISION = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"


def sample_external():
    """Sample source-order strata without replacement using one seed-42 RNG."""
    rng = random.Random(42)
    selected, hashes = [], {}
    for dataset in ("squad", "repliqa"):
        path = EXTERNAL / f"{dataset}_dev.jsonl"
        hashes[str(path.relative_to(PROJECT_ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        records = load_jsonl(path)
        for label in (True, False):
            pool = [e for e in records if e["answerable"] is label]
            selected.extend(dict(e, dataset=dataset) for e in rng.sample(pool, 50))
    if len({e["id"] for e in selected}) != 200:
        raise ValueError("Duplicate selected IDs")
    baseline = load_jsonl(DATASET_PATH)
    def norm(value):
        return " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    baseline_ids = {b["id"] for b in baseline}
    baseline_pairs = {(norm(b["context"]), norm(b["question"])) for b in baseline}
    baseline_passages = {norm(b["context"]) for b in baseline}
    overlap = {
        "ids": [e["id"] for e in selected if e["id"] in baseline_ids],
        "context_question": [
            e["id"] for e in selected
            if (norm(e["context"]), norm(e["question"])) in baseline_pairs
        ],
        "passages": [
            e["id"] for e in selected if norm(e["context"]) in baseline_passages
        ],
    }
    manifest = {
        "seed": 42,
        "method": "random.Random(42).sample; source order; squad then repliqa; answerable then unanswerable; 50 per stratum",
        "source_sha256": hashes,
        "baseline_overlap": overlap,
        "selected": [
            {"example_id": e["id"], "dataset": e["dataset"], "answerable": e["answerable"]}
            for e in selected
        ],
    }
    return selected, manifest


def write_jsonl(path, records):
    with path.open("x", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def prediction_record(example, response):
    return {
        "example_id": example["id"],
        "dataset": example["dataset"],
        "context": example["context"],
        "question": example["question"],
        "reference_answer": example["answer"],
        "gold_answerable": example["answerable"],
        "prediction": response,
        "model": MODEL_NAME,
        "enable_thinking": False,
        "do_sample": False,
        "max_new_tokens": MAX_NEW_TOKENS,
    }


def check_context_budget(lengths, context_window):
    oversized = [r for r in lengths if r["input_tokens"] + MAX_NEW_TOKENS > context_window]
    if oversized:
        raise ValueError(f"Context budget exceeded; stop for review: {oversized}")


def run_external():
    """Offline preflight, four-case smoke test, then all 200 selected records."""
    import os
    import platform
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from huggingface_hub import snapshot_download
    from transformers import AutoConfig, AutoTokenizer
    import torch
    import transformers
    from src.inference.qwen import SYSTEM_PROMPT, format_messages

    examples, manifest = sample_external()
    M2E.mkdir(parents=True, exist_ok=False)
    def save(name, value):
        with (M2E / name).open("x") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
    save("manifest.json", manifest)
    snapshot = snapshot_download(
        MODEL_NAME, revision=M2E_MODEL_REVISION, local_files_only=True,
        allow_patterns=["*.json", "*.txt", "*.safetensors"],
    )
    # Verify every checkpoint shard exists before loading or generating.
    index = json.loads((Path(snapshot) / "model.safetensors.index.json").read_text())
    for shard in set(index["weight_map"].values()):
        if not (Path(snapshot) / shard).is_file():
            raise FileNotFoundError(shard)
    tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True)
    config = AutoConfig.from_pretrained(snapshot, local_files_only=True)
    window = min(config.max_position_embeddings, tokenizer.model_max_length)
    lengths = []
    for example in examples:
        inputs = tokenizer.apply_chat_template(
            format_messages(example["context"], example["question"]),
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
            return_dict=True,
        )
        lengths.append({
            "example_id": example["id"],
            "dataset": example["dataset"],
            "input_tokens": len(inputs["input_ids"]),
        })
    save("input_lengths.json", {"context_window": window, "reserved_output_tokens": MAX_NEW_TOKENS, "examples": lengths})
    check_context_budget(lengths, window)
    print(f"Preflight passed: maximum input {max(r['input_tokens'] for r in lengths)}, window {window}", flush=True)
    tokenizer, model = load_qwen(snapshot)
    save("configuration.json", {
        "model": MODEL_NAME,
        "revision": Path(snapshot).name,
        "system_prompt": SYSTEM_PROMPT,
        "enable_thinking": False,
        "do_sample": False,
        "max_new_tokens": MAX_NEW_TOKENS,
        "pad_token_id": tokenizer.eos_token_id,
        "torch_dtype": str(model.dtype),
        "device": str(model.device),
        "device_map": "auto",
        "context_window": window,
        "truncation": False,
        "python": platform.python_version(),
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "generation_config": model.generation_config.to_dict(),
        "decode": "skip_special_tokens=True, strip() as M2B"
    })
    def predict(e):
        response = generate_answer(model, tokenizer, e["context"], e["question"], MAX_NEW_TOKENS)
        if not response:
            raise ValueError(f"Empty output: {e['id']}")
        return prediction_record(e, response)
    smoke = [predict(examples[i]) for i in (0, 50, 100, 150)]
    write_jsonl(M2E / "smoke_predictions.jsonl", smoke)
    from scripts.score_dev_baseline import validate_alignment
    validate_alignment([examples[i] for i in (0, 50, 100, 150)], smoke)
    print("Smoke passed: all four strata generated nonempty, aligned responses", flush=True)
    # Reuse smoke outputs for those four selected examples; no duplicate inference.
    smoke_by_id = {p["example_id"]: p for p in smoke}
    with (M2E / "predictions.jsonl").open("x") as handle:
        for i, e in enumerate(examples, 1):
            record = smoke_by_id[e["id"]] if e["id"] in smoke_by_id else predict(e)
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            print(f"{i}/200 {e['id']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", action="store_true")
    args = parser.parse_args()
    run_external() if args.external else main()
