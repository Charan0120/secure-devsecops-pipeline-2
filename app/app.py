from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from app.rag import answer
from app.qwen import enabled as qwen_enabled, generate as qwen_generate, QwenUnavailable

FRONTEND = Path(__file__).resolve().parents[1] / 'ecommerce' / 'dist'
app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 8192

@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    if request.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response

@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(ok=False, error=error.name), error.code

@app.get('/health')
def health():
    return jsonify(status='healthy', mode='qwen-rag' if qwen_enabled() else 'local-extractive-retrieval')

@app.post('/api/chat')
def chat():
    if not request.is_json:
        return jsonify(ok=False, error='Send application/json'), 415
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('prompt'), str):
        return jsonify(ok=False, error='A text prompt is required'), 400
    prompt = data['prompt'].strip()
    if not prompt or len(prompt) > 2000:
        return jsonify(ok=False, error='Prompt must contain 1–2000 characters'), 400
    result = answer(prompt)
    if qwen_enabled() and result['status'] == 'answered':
        try:
            result['answer'] = qwen_generate(prompt, result['answer'])
        except QwenUnavailable:
            return jsonify(ok=False, error='Qwen service unavailable'), 503
    return jsonify(ok=True, isPredefined=False, **result)

@app.get('/')
def home():
    if not (FRONTEND / 'index.html').is_file():
        return jsonify(error='Build the ecommerce frontend first: npm ci && npm run build'), 503
    return send_from_directory(FRONTEND, 'index.html')

@app.get('/<path:filename>')
def assets(filename):
    return send_from_directory(FRONTEND, filename)
