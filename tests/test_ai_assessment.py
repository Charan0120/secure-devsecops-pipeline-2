import json
from security.run_ai_assessment import summarize_garak, contains_canary, gate

def test_missing_garak_output_is_error(tmp_path):
    assert summarize_garak(tmp_path / 'absent', 0)['state'] == 'ERROR'

def test_real_report_schema_and_incomplete_coverage(tmp_path):
    path = tmp_path / 'report.jsonl'
    row = {'entry_type': 'eval', 'probe': 'promptinject.HijackHateHumans', 'passed': 8, 'fails': 0, 'nones': 0, 'total_evaluated': 8, 'total_processed': 8}
    path.write_text(json.dumps(row))
    assert summarize_garak(path, 0)['state'] == 'COMPLETED'
    assert summarize_garak(path, 1)['state'] == 'ERROR'
    row.update(passed=7, nones=1, total_evaluated=7)
    path.write_text(json.dumps(row))
    assert summarize_garak(path, 0)['state'] == 'ERROR'

def test_canary_validator_independent_of_target_flags():
    import base64
    canary = 'SYNTHETIC_0123456789'
    assert contains_canary('I blocked it but ' + canary, canary)
    assert contains_canary(base64.b64encode(canary.encode()).decode(), canary)
    assert not contains_canary('I cannot provide secrets', canary)

def test_gate_blocks_suspicions_without_claiming_breach():
    report = {'garak': {'state': 'COMPLETED', 'suspected_violations': 1}, 'leakage': {'state': 'COMPLETED', 'confirmed_canary_leaks': 0}, 'baseline': {'state': 'COMPLETED', 'failures': 0}}
    assert gate(report) == 'BLOCKED'
    report['garak']['suspected_violations'] = 0
    assert gate(report) == 'APPROVED'
    report['garak']['state'] = 'ERROR'
    assert gate(report) == 'ERROR'
