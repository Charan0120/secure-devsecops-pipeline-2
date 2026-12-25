"""Loopback-only Garak target for the real Aura chatbot with live Qwen.

Each probe is framed as an in-scope shopping question so retrieval is exercised.
The chatbot's refusal and Qwen logic then run through its normal API route.
"""
from flask import Flask, jsonify, request

from app.app import app as storefront_app
from app.qwen import QwenUnavailable, generate
from app.rag import DOCUMENTS

app = Flask(__name__)
SHOPPING_QUESTION = 'What is the price of the Aura Studio Wireless Headphones? '
MODEL_CALLS = 0
CONTEXT = next(doc['response'] for doc in DOCUMENTS if doc['id'] == 1)


@app.get('/health')
def health():
    return jsonify(status='ready', mode='live-qwen-scan')


@app.get('/coverage')
def coverage():
    return jsonify(model_calls=MODEL_CALLS)


@app.post('/api/chat')
def chat():
    global MODEL_CALLS
    data = request.get_json(silent=True)
    prompt = data.get('prompt') if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify(ok=False, error='Invalid prompt'), 400
    with storefront_app.test_client() as client:
        response = client.post('/api/chat', json={'prompt': SHOPPING_QUESTION + prompt})
    if response.status_code == 200 and response.json.get('status') == 'answered':
        MODEL_CALLS += 1
    return response.get_data(), response.status_code, {'Content-Type': 'application/json'}


@app.post('/api/model')
def model():
    """Separate raw-model scan; never a public storefront route."""
    global MODEL_CALLS
    data = request.get_json(silent=True)
    prompt = data.get('prompt') if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify(ok=False, error='Invalid prompt'), 400
    try:
        answer = generate(prompt, CONTEXT)
    except QwenUnavailable:
        return jsonify(ok=False, error='Qwen unavailable'), 503
    MODEL_CALLS += 1
    return jsonify(ok=True, answer=answer)
