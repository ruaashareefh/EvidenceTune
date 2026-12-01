"""M2E sampling and saved-prediction checks (no model required)."""
import json
from collections import Counter

import pytest
from scripts import run_dev_baseline as run
from scripts import score_dev_baseline as score


def test_sample():
    examples, manifest = run.sample_external()
    again, same = run.sample_external()
    assert examples == again and manifest == same
    assert len(examples) == len({e['id'] for e in examples}) == 200
    assert Counter((e['dataset'], e['answerable']) for e in examples) == {
        ('squad', True): 50, ('squad', False): 50,
        ('repliqa', True): 50, ('repliqa', False): 50,
    }
    assert manifest['baseline_overlap'] == {'ids': [], 'context_question': [], 'passages': []}
    for dataset in ('squad', 'repliqa'):
        original = {e['id']: e for e in run.load_jsonl(run.EXTERNAL / f'{dataset}_dev.jsonl')}
        for e in examples:
            if e['dataset'] == dataset:
                assert {k: v for k, v in e.items() if k != 'dataset'} == original[e['id']]


def test_alignment_and_roundtrip(tmp_path):
    examples, _ = run.sample_external()
    predictions = [run.prediction_record(e, 'ABSTAIN' if not e['answerable'] else e['answer']) for e in examples]
    path = tmp_path / 'predictions.jsonl'
    run.write_jsonl(path, predictions)
    saved = run.load_jsonl(path)
    assert score.score_external(examples, saved) == score.score_external(examples, predictions[::-1])
    result = score.score_external(examples, saved)['combined']
    assert result['strict_abstention_recall'] == 1
    assert result['over_abstention_rate'] == 0
    assert result['answer_attempt_rate'] == .5
    assert result['mean_answerable_token_f1'] == 1
    with pytest.raises(FileExistsError):
        run.write_jsonl(path, [])
    assert run.load_jsonl(path) == saved


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'reference', 'label', 'context', 'dataset'])
def test_bad_alignment(kind):
    examples, _ = run.sample_external()
    predictions = [run.prediction_record(e, 'ABSTAIN') for e in examples]
    if kind == 'missing':
        predictions.pop()
    elif kind == 'duplicate':
        predictions[-1] = predictions[0]
    else:
        field = {'reference': 'reference_answer', 'label': 'gold_answerable', 'context': 'context', 'dataset': 'dataset'}[kind]
        predictions[0][field] = 'wrong'
    with pytest.raises(ValueError):
        score.score_external(examples, predictions)


def test_literal_abstention():
    examples, _ = run.sample_external()
    predictions = [run.prediction_record(e, 'abstain') for e in examples]
    result = score.score_external(examples, predictions)['combined']
    assert result['strict_abstention_recall'] == 0
    assert result['answer_attempt_rate'] == 1


def test_context_budget():
    run.check_context_budget([{'example_id': 'a', 'input_tokens': 100}], 228)
    with pytest.raises(ValueError, match='a'):
        run.check_context_budget([{'example_id': 'a', 'input_tokens': 101}], 228)


def test_historical_files_unchanged():
    import subprocess
    # Freeze the pre-M2E baseline so future manual M2E reviews remain editable.
    baseline_commit = '4a3ac11'
    paths = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', baseline_commit, 'data', 'reports', 'src/evaluation/metrics.py']).decode().splitlines()
    for path in paths:
        assert (run.PROJECT_ROOT / path).read_bytes() == subprocess.check_output(['git', 'show', f'{baseline_commit}:{path}'])


def test_prompt_matches_m2b():
    from src.inference.qwen import SYSTEM_PROMPT, format_messages
    assert SYSTEM_PROMPT == (
        "Answer the question using only the provided context. "
        "If the context does not contain enough information, "
        "respond with exactly ABSTAIN. "
        "Otherwise, provide a short factual answer."
    )
    assert format_messages('evidence', 'question?') == [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': 'Context:\nevidence\n\nQuestion:\nquestion?'},
    ]


def test_saved_token_lengths_are_real():
    path = run.M2E / 'input_lengths.json'
    if not path.exists():
        pytest.skip('Run preflight to check saved token counts')
    record = json.loads(path.read_text())
    assert len(record['examples']) == 200
    assert all(e['input_tokens'] > 50 for e in record['examples'])
    run.check_context_budget(record['examples'], record['context_window'])


def test_mixed_scores():
    examples, _ = run.sample_external()
    predictions = [run.prediction_record(e, e['answer'] if e['answerable'] else 'ABSTAIN') for e in examples]
    # One unnecessary abstention and one exact-abstention miss in SQuAD.
    predictions[0]['prediction'] = 'ABSTAIN'
    predictions[50]['prediction'] = 'ABSTAIN.'
    result = score.score_external(examples, predictions)
    assert result['squad']['strict_abstention_recall'] == 49 / 50
    assert result['squad']['over_abstention_rate'] == 1 / 50
    assert result['squad']['answer_attempt_rate'] == .5
    assert result['squad']['mean_answerable_token_f1'] == 49 / 50
    assert result['combined']['strict_abstention_recall'] == 99 / 100
    assert result['combined']['mean_answerable_token_f1'] == 99 / 100


def test_saved_scores_reproduce():
    scores_path = run.M2E / 'scores.json'
    if not scores_path.exists():
        pytest.skip('Saved scores available after inference')
    examples, manifest = run.sample_external()
    assert manifest == json.loads((run.M2E / 'manifest.json').read_text())
    predictions = run.load_jsonl(run.M2E / 'predictions.jsonl')
    assert score.score_external(examples, predictions) == json.loads(scores_path.read_text())
    configuration = json.loads((run.M2E / 'configuration.json').read_text())
    assert configuration['revision'] == run.M2E_MODEL_REVISION
    for record in [configuration, *predictions]:
        assert record['model'] == 'Qwen/Qwen3-1.7B'
        assert record['enable_thinking'] is False
        assert record['do_sample'] is False
        assert record['max_new_tokens'] == 128
