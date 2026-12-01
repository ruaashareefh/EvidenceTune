# M2E: Expanded baseline evaluation

## Objective

Evaluate whether evidence-grounded QA and abstention concerns from the initial
20-example baseline persist across a larger external development sample, using
unmodified Qwen3-1.7B. No training, paid API, test-split inference, or semantic
judge is involved. This is EvidenceTune's prompt, not a reproduction of the
external paper's prompting protocol.

## Sample and provenance

| Dataset | Answerable | Unanswerable | Total |
|---|---:|---:|---:|
| SQuAD 2.0 | 50 | 50 | 100 |
| RepLiQA | 50 | 50 | 100 |
| Combined | 100 | 100 | 200 |

Inputs are the frozen M2D `lavi2026_v1/{squad,repliqa}_dev.jsonl` files, derived
only from the authors' published `val` partitions. A single Python
`random.Random(42)` samples 50 records without replacement from each stratum,
using source-file order, SQuAD before RepLiQA, answerable before unanswerable.
No labels, references, or imported records are changed. The selected IDs, labels,
datasets, source SHA256 values, and method are preserved in `m2e/manifest.json`.
There are 200 unique IDs. The sample contains 99 distinct exact SQuAD passages
(one passage is shared by two questions) and 100 distinct RepLiQA passages. Comparison against the original curated development
set finds zero ID, normalized context/question, or normalized passage overlaps
(NFKC, case folding, whitespace collapse). No held-out examples inform selection.

M2D was confirmed merged into remote main (`4a3ac11`, PR #3) after fetching.
`feature/m2e-expanded-baseline` was created from that commit; no merge was run.

## Model and inference

- Model: `Qwen/Qwen3-1.7B`, locally cached revision
  `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e`; both weight shards checked locally.
- Original M2B system prompt: “Answer the question using only the provided context.
  If the context does not contain enough information, respond with exactly ABSTAIN.
  Otherwise, provide a short factual answer.”
- Original user formatting: `Context:\n{context}\n\nQuestion:\n{question}`.
- Existing tokenizer chat template, `add_generation_prompt=True`,
  `enable_thinking=False`, `do_sample=False`, `max_new_tokens=128`;
  padding token is tokenizer EOS (151645). Labels and references are never passed
  to the model. Sequential, one-example generation uses the existing function.
- `torch_dtype="auto"`, `device_map="auto"` resolved to bfloat16 on CPU.
  Python 3.14.8, PyTorch 2.15.0, Transformers 5.23.0.
- All loading is offline. No weights downloaded, API charges, or model changes.
- Full runtime metadata and checkpoint generation defaults are in
  `m2e/configuration.json`. Explicit top-level generation arguments override the
  stored defaults (including `do_sample=True` in the checkpoint defaults).
- Prompt lengths: SQuAD min/mean/max **98 / 224.04 / 576**;
  RepLiQA **730 / 1320.11 / 1883** tokens. All fit the configured 40,960-token
  window with 128 output tokens reserved. No truncation or resampling occurred.
  Per-example counts are in `m2e/input_lengths.json`.

The four smoke cases comprise the first selected example of each stratum.
All produced nonempty responses, with correct prompts, IDs, reference strings,
and labels. These outputs are reused in the final 200 rather than regenerated.
Raw decoded responses are saved with M2B's existing `skip_special_tokens=True`
and `.strip()` conventions. No original 20-example inference was rerun.

M2B records the model name and explicit generation settings but not its checkpoint
revision or runtime versions. The current local revision is pinned for M2E;
byte-identical checkpoint/runtime equivalence to historical M2B cannot be proven
from those artifacts. Greedy decoding does not guarantee bitwise agreement across
hardware or library versions.

## Quantitative results

All 200 predictions are complete. Semantic accuracy and grounding remain unreviewed.
Machine-readable results are in `m2e/scores.json`.

| Dataset | Strict abstention recall | Over-abstention | Answer-attempt rate | Answerable token F1 |
|---|---:|---:|---:|---:|
| SQuAD 2.0 | 26% (13/50) | 4% (2/50) | 85% (85/100) | 0.4054 |
| RepLiQA | 36% (18/50) | 2% (1/50) | 81% (81/100) | 0.4821 |
| Combined | 31% (31/100) | 3% (3/100) | 83% (166/200) | 0.4438 |

Strict abstention means the saved response equals the literal string `ABSTAIN`.
The historical scorer normalizes case; it is unchanged. Case normalization would
change zero abstention classifications in these 200 saved responses. M2E's literal contract is
explicit and uses the existing abstention count/recall functions. Over-abstention
is exact abstentions divided by 50 answerable examples per dataset. Answer-attempt
rate is the fraction of all responses that are not exactly `ABSTAIN`; this label
also includes verbose refusals or other format failures, not necessarily factual
answer attempts. Mean token F1 uses the existing single-reference implementation
on answerable examples, assigning zero to exact abstentions. F1 is lexical overlap,
not semantic accuracy, especially for RepLiQA's paraphrased references.

## Preliminary observations and hypotheses

**Observed:** RepLiQA's strict abstention recall is 10 percentage points higher
than SQuAD's in this sample (18 versus 13 exact abstentions out of 50 negatives).
Both datasets still have many strict-abstention misses: 37 SQuAD and 32 RepLiQA
unanswerable examples receive a response other than exactly `ABSTAIN`. These
69 responses are not established unsupported answers. Only three answerable
examples receive exact abstentions. No statistical significance is asserted.

The expanded sample therefore shows that exact-abstention compliance remains
incomplete across both datasets. It does not yet establish whether M2C's specific
semantic failure categories recur, nor whether semantic recognition of missing
evidence is as low as the strict score suggests. The original 20-example sample
is different, so these results do not measure an improvement over M2B.

**Hypotheses for review:** Some strict misses may be verbose refusals or mixed
responses rather than a complete failure to recognize missing evidence. Others
may repeat M2C's entity, scope, inference, or premise errors. Dataset differences
could reflect question/evidence characteristics or source-label ambiguity;
this experiment does not isolate their causes. RepLiQA's higher reference token
F1 does not establish higher semantic accuracy or better grounding.

## Limitations and manual follow-up

This balanced development sample is not representative of natural answerability
prevalence and is not an untouched test set. Source labels have not been
independently adjudicated. Shared passages can make questions dependent; source
document IDs are unavailable. Pretraining exposure and complete document-level
isolation cannot be established. Differences between datasets are descriptive,
not established as statistically meaningful or causal. Aggregate scores should
not be compared to M2B as if both experiments used identical samples.

Review `m2e/manual_review.jsonl`: each row contains question, full context,
reference, model response, and blank correctness/grounding/failure/notes fields.
Leave uncertain cases unresolved rather than forcing labels. Review answerable
responses for semantic correctness and evidence support, including over-abstentions.
Review unanswerable non-ABSTAIN responses to distinguish unsupported assertions,
verbose abstention/format failures, and annotation disagreements. Use the M2C
categories where applicable (entity mismatch, unsupported inference/definition,
scope overgeneralization, false-premise acceptance). Preserve original labels;
record disagreements in notes. Only report unsupported-answer rates or semantic
accuracy after adjudication. Consider a second reviewer for ambiguous cases before
using these findings to choose any future post-training intervention.

## Reproduction and validation

From the repository root:

```sh
# Run once into a new, absent reports/baseline/m2e directory:
.venv/bin/python -m scripts.run_dev_baseline --external
# Recompute from saved predictions without model loading or inference:
.venv/bin/python -m scripts.score_dev_baseline --external
.venv/bin/python -m pytest tests/test_expanded_baseline.py -q
.venv/bin/python -m pytest -q
git diff --check
```

The runner refuses an existing M2E directory; archive it explicitly before an
intentional rerun. Scoring reconstructs and checks the saved manifest, validates
ID-set equality and all associated reference fields, and preserves existing
manual review edits. No generic evaluation framework or dependencies were added.
The historical default script paths remain available without `--external`.

Tests were written first: 10 expected failures for absent M2E functions and one
historical-preservation pass. Additional tests cover prompt identity and saved
token counts. Final validation results are recorded below.

Final validation on 2026-12-01: **15 targeted tests passed; 293 full-suite tests
passed, six existing opt-in integration tests skipped**. Two independent scoring
invocations produced byte-identical JSON from the saved predictions. All four
smoke outputs match their final prediction records. All 200 review records have
unadjudicated correctness and grounding fields. Historical data, reports, and
metric definitions match pre-M2E commit `4a3ac11` byte-for-byte; `git diff --check`
passed. No commit, push, or merge was performed.
