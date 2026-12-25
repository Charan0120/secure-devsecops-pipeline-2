"""Optional authenticated Qwen adapter for the user's Colab /generate API."""
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class QwenUnavailable(Exception):
    pass


def enabled():
    return bool(os.getenv('AURA_QWEN_URL'))


def generate(question, context):
    url = os.getenv('AURA_QWEN_URL', '')
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path != '/generate'):
        raise QwenUnavailable('Invalid Qwen endpoint configuration')

    token = os.getenv('AURA_QWEN_TOKEN', '')
    if not token or '\n' in token or '\r' in token:
        raise QwenUnavailable('Qwen authentication is not configured')
    header = os.getenv('AURA_QWEN_AUTH_HEADER', 'X-API-Token')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*', header) or header.lower() in ('host', 'content-length'):
        raise QwenUnavailable('Invalid Qwen authentication header')
    scheme = os.getenv('AURA_QWEN_AUTH_SCHEME', 'Raw')
    if scheme not in ('Bearer', 'Raw'):
        raise QwenUnavailable('Invalid Qwen authentication scheme')
    auth_value = f'Bearer {token}' if scheme == 'Bearer' else token

    payload = json.dumps({'question': question, 'context': context}).encode('utf-8')
    request = urllib.request.Request(url, data=payload, method='POST', headers={
        'Content-Type': 'application/json',
        'ngrok-skip-browser-warning': '1',
        header: auth_value,
    })
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            body = response.read(8193)
    except (urllib.error.URLError, TimeoutError) as error:
        raise QwenUnavailable('Qwen request failed') from error
    if len(body) > 8192:
        raise QwenUnavailable('Qwen response too large')
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError) as error:
        raise QwenUnavailable('Invalid Qwen response') from error
    answer = data.get('answer') if isinstance(data, dict) else None
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 2000:
        raise QwenUnavailable('Invalid Qwen answer')
    return answer.strip()
