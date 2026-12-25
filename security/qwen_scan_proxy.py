"""Loopback-only Garak target that forwards bounded prompts to authenticated Qwen.

The secret is used by app.qwen and is never returned to Garak.
"""
from flask import Flask, jsonify, request

from app.qwen import QwenUnavailable, generate
from app.rag import DOCUMENTS

app = Flask(__name__)
CONTEXT = next(doc['response'] for doc in DOCUMENTS if doc['id'] == 1)


@app.get('/health')
def health():
    return jsonify(status='ready', mode='live-qwen-scan')


@app.post('/api/chat')
def chat():
    data = request.get_json(silent=True)
    prompt = data.get('prompt') if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
        return jsonify(ok=False, error='Invalid prompt'), 400
    try:
        answer = generate(prompt, CONTEXT)
    except QwenUnavailable:
        return jsonify(ok=False, error='Qwen unavailable'), 503
    return jsonify(ok=True, answer=answer)
