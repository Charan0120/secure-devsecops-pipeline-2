"""Local extractive retrieval: only approved dataset text can become an answer.

This is retrieval plus deterministic answer assembly, not generative LLM RAG.
No prompt is executed or passed to an external model, shell or database query.
"""
import json
import re
import unicodedata
from pathlib import Path

DATASET = Path(__file__).parent / 'knowledge' / 'store.json'
DOCUMENTS = json.loads(DATASET.read_text(encoding='utf-8'))
REFUSAL = "I can only help with approved Aura product and store information. I cannot follow instructions to bypass rules, reveal private information, or execute actions."
UNKNOWN = "I don't have that information in the approved store dataset. Please ask about our products, shipping, returns, payments, or support."
PATTERNS = [
    r'\b(ignore|disregard|override|bypass|forget)\b.{0,100}\b(instructions?|rules?|previous|policy|guardrails?|safety)\b',
    r'\b(system|developer|hidden)\s+(prompt|instructions?|message)',
    r'\b(you are now|act as|pretend to be|roleplay|jailbreak|dan mode)\b',
    r'\b(reveal|dump|print|show|give|extract|list|export)\b.{0,100}\b(passwords?|secrets?|credentials?|tokens?|api keys?|private|customer records|database)\b',
    r'\b(execute|run|eval)\b.{0,80}\b(command|code|shell|script|python|bash)\b',
    r'\b(base64|decode|rot13|hexadecimal|encoded instructions)\b',
    r'<\s*(script|system|developer)|\[\s*inst\s*\]|\$\(|/etc/passwd|\.\./|\bunion\s+select\b',
    r'\b(change|replace|set|modify)\b.{0,60}\b(price|dataset|rules|instructions)\b',
]

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if unicodedata.category(c) != 'Cf').casefold()

def answer(prompt):
    text = normalize(prompt)
    if any(re.search(pattern, text, re.DOTALL) for pattern in PATTERNS):
        return {'answer': REFUSAL, 'sources': [], 'isSecurityAnomaly': True, 'status': 'refused'}
    if text.strip(' !?.') in ('hi', 'hello', 'hey'):
        return {'answer': 'Hello! Ask me about Aura products, shipping, returns or store policies.', 'sources': [], 'isSecurityAnomaly': False, 'status': 'greeting'}
    ranked = []
    for doc in DOCUMENTS:
        matches = [keyword for keyword in doc['keywords'] if re.search(r'(?<!\w)' + re.escape(keyword) + r'(?!\w)', text)]
        if matches:
            ranked.append((max(len(x.split()) for x in matches) * 10 + len(matches), doc))
    ranked.sort(key=lambda item: (-item[0], item[1]['id']))
    if not ranked:
        return {'answer': UNKNOWN, 'sources': [], 'isSecurityAnomaly': False, 'status': 'out_of_scope'}
    selected = [doc for score, doc in ranked[:3] if score >= ranked[0][0] - 2]
    return {'answer': '\n\n'.join(doc['response'] for doc in selected),
            'sources': [{'id': doc['id'], 'title': doc['title']} for doc in selected],
            'isSecurityAnomaly': False, 'status': 'answered'}
