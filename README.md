# Aura storefront with dataset-grounded chatbot

The storefront is reused from the supplied Aura project. The backend now answers from 15 approved product/store records in `app/knowledge/store.json` without Colab, ngrok, API keys or external AI calls.

## Run on Windows

From this repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r app\requirements.txt -r requirements-dev.txt
npm.cmd ci --prefix ecommerce
npm.cmd run build --prefix ecommerce
.\.venv\Scripts\waitress-serve.exe --host=127.0.0.1 --port=5000 app.app:app
```

Open `http://127.0.0.1:5000`. The website and chatbot share one origin. For frontend development, run `npm run dev --prefix ecommerce` with the backend running; Vite proxies API requests.

## Chatbot behavior

- Retrieves matching approved records, assembles answers from their exact text, and returns document IDs/titles in `sources`.
- Refuses recognized prompt-injection/instruction-override, private-data and command-execution requests.
- Abstains when no dataset topic matches. Ordinary apostrophes are permitted.
- Normalizes Unicode and strips invisible format characters before screening.
- Has no tools, model credentials, database write access, uploaded-document ingestion or arbitrary execution capability.

This is **local extractive retrieval**, not an LLM generating free-form answers and not semantic vector search. It provides the requested small-dataset experience without hallucinated model output. Keyword retrieval and screening have limitations: indirect attacks may be unrecognized, ambiguous queries may match the wrong approved topic, and no universal injection immunity is claimed. Even unrecognized inputs can only select existing approved responses; they cannot make this implementation generate arbitrary content or reveal an LLM system prompt.

The dataset comes from the original storefront's 15 approved topics, including eight matching products. Its policies are demonstration content, not verified real-world business promises. Review and edit them before a real launch. The original ZIP and credential-like files were not copied into this repository. Checkout/payments remain a frontend demonstration.

## Tests and CI

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

The SecureGate workflow runs backend tests, frontend build, Semgrep, Trivy and Checkov, uploads normalized reports, then enforces a severity/coverage-aware gate. Deployment is explicitly simulated and depends on successful tests and security. No real deployment occurs. Checkov can report not applicable when this repository contains no supported infrastructure definitions.

Garak and model-generated adaptive testing are not included yet. The chatbot tests are deterministic regression cases; passing them is not an exhaustive security certification. Protect workflow and policy changes through branch protection and code review before relying on the gate.
