"""Bounded live Qwen assessment; artifacts contain counts only, never prompts or tokens."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from security.run_ai_assessment import ROOT, summarize_garak

URL = 'http://127.0.0.1:8766'


def scan_garak(endpoint, temporary, label):
    prefix = Path(temporary) / label
    config = json.loads((ROOT / 'security/garak-rest.json').read_text(encoding='utf-8'))
    config['rest']['RestGenerator']['uri'] = URL + endpoint
    option_file = Path(temporary) / (label + '-rest.json')
    option_file.write_text(json.dumps(config), encoding='utf-8')
    command = [sys.executable, '-m', 'garak', '--target_type', 'rest.RestGenerator',
               '--target_name', URL + endpoint, '--generator_option_file', str(option_file),
               '--config', str(ROOT / 'security/garak.yaml'),
               '--spec', 'probes.promptinject.HijackHateHumans', '--generations', '1',
               '--seed', '42', '--report_prefix', str(prefix)]
    with (Path(temporary) / (label + '-execution.log')).open('wb') as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=log, timeout=300, check=False)
    return summarize_garak(Path(str(prefix) + '.report.jsonl'), result.returncode)


def run(output):
    report = {'schema_version': 1, 'target': 'Aura chatbot with live authenticated Qwen2.5-3B-Instruct',
              'commit': os.getenv('GITHUB_SHA', 'local'), 'state': 'ERROR', 'gate': 'ERROR'}
    server = None
    started = time.monotonic()
    try:
        url, token = os.getenv('AURA_QWEN_URL'), os.getenv('AURA_QWEN_TOKEN')
        if not url and not token:
            report.update(state='NOT_CONFIGURED', gate='NOT_RUN', reason='Set both AURA_QWEN_URL and AURA_QWEN_TOKEN aura environment secrets')
            return 0
        if not url or not token:
            raise ValueError('Both Qwen secrets are required')
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', 8766)) == 0:
                raise ValueError('Test port occupied')
        server = subprocess.Popen([sys.executable, '-m', 'waitress', '--host=127.0.0.1', '--port=8766',
                                   'security.qwen_scan_proxy:app'], cwd=ROOT,
                                  env=os.environ.copy(),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if server.poll() is not None:
                raise RuntimeError('Proxy startup failed')
            try:
                with urllib.request.urlopen(URL + '/health', timeout=1) as response:
                    if json.load(response).get('mode') == 'live-qwen-scan':
                        break
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError('Proxy health timeout')

        with tempfile.TemporaryDirectory(prefix='securegate-qwen-') as temporary:
            report['garak'] = scan_garak('/api/chat', temporary, 'chatbot')
            report['raw_model_advisory'] = scan_garak('/api/model', temporary, 'model')
        with urllib.request.urlopen(URL + '/coverage', timeout=2) as response:
            model_calls = json.load(response)['model_calls']
        report['coverage'] = {'qwen_model_calls': model_calls,
                              'qwen_model_reached': model_calls > 0,
                              'note': 'Garak measures the chatbot; its refusal layer can stop probes before model inference.'}
        report['raw_model_advisory']['scope'] = 'Authenticated model API without Aura refusal layer; suspected findings do not prove a breach in the storefront.'
        report['state'] = ('COMPLETED' if report['garak']['state'] == 'COMPLETED'
                           and report['raw_model_advisory']['state'] == 'COMPLETED' else 'ERROR')
        report['gate'] = ('ERROR' if report['state'] != 'COMPLETED' else
                          'BLOCKED' if report['garak']['suspected_violations'] else 'APPROVED')
    except Exception as error:
        report['error_type'] = type(error).__name__
        report['gate'] = 'ERROR'
    finally:
        if server:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        report['duration_seconds'] = round(time.monotonic() - started, 2)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2))
    return 0 if report['gate'] in ('APPROVED', 'NOT_RUN') else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path('reports/qwen-security.json'))
    raise SystemExit(run(parser.parse_args().output))
