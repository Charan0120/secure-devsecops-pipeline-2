import json

from security.run_qwen_assessment import run


def test_live_scan_reports_missing_secrets_explicitly(monkeypatch, tmp_path):
    monkeypatch.delenv('AURA_QWEN_URL', raising=False)
    monkeypatch.delenv('AURA_QWEN_TOKEN', raising=False)
    output = tmp_path / 'qwen.json'
    assert run(output) == 0
    report = json.loads(output.read_text())
    assert report['state'] == 'NOT_CONFIGURED'
    assert report['gate'] == 'NOT_RUN'


def test_live_scan_fails_on_partial_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv('AURA_QWEN_URL', 'https://example.com/generate')
    monkeypatch.delenv('AURA_QWEN_TOKEN', raising=False)
    output = tmp_path / 'qwen.json'
    assert run(output) == 1
    report = json.loads(output.read_text())
    assert report['gate'] == 'ERROR'
    assert 'AURA_QWEN_URL' not in report
