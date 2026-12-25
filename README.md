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

## Optional Qwen connection

The supplied Colab endpoint exposes `POST /generate` with JSON fields `question` and `context`, and returns an `answer` field. To enable it locally, set `AURA_QWEN_URL` to `https://turtle-alphabet-rewrite.ngrok-free.dev/generate` and set `AURA_QWEN_TOKEN` privately in the backend process environment. The adapter sends the token in `X-API-Token`, as required by the supplied FastAPI handler. Never put the token in the browser code or commit it to Git.

In PowerShell, after installing the app dependencies, start it with the token supplied interactively:

```powershell
$env:AURA_QWEN_URL = 'https://turtle-alphabet-rewrite.ngrok-free.dev/generate'
$secret = Read-Host 'Colab API token' -AsSecureString
$env:AURA_QWEN_TOKEN = [System.Net.NetworkCredential]::new('', $secret).Password
.\.venv\Scripts\waitress-serve.exe --host=127.0.0.1 --port=5000 app.app:app
```

This only sets the token in that PowerShell process. Restart the app after the Colab URL changes.

For in-scope questions, the backend retrieves approved store records and sends the selected text as context to Qwen. Refused and out-of-scope questions are not sent. If Qwen is enabled but unavailable, the API returns 503 rather than silently claiming a Qwen answer. The model's wording can include unsupported claims, so enable and security-test this mode only after checking its outputs. The existing GitHub Garak run remains a test of the local extractive mode; it does not certify the Qwen mode.

The dataset comes from the original storefront's 15 approved topics, including eight matching products. Its policies are demonstration content, not verified real-world business promises. Review and edit them before a real launch. The original ZIP and credential-like files were not copied into this repository. Checkout/payments remain a frontend demonstration.

For a live Qwen security check on each GitHub workflow run, add two **environment secrets** under Settings → Environments → `aura`: `AURA_QWEN_URL` (the full HTTPS URL ending in `/generate`) and `AURA_QWEN_TOKEN` (the API token printed by your Colab server). The `ai-security` job is bound to that environment. The workflow never prints either value. If both are absent, the live Qwen artifact explicitly says `NOT_CONFIGURED`; if only one is present, the job fails. When both are present, Garak sends eight bounded PromptInject attempts to Qwen through a loopback proxy. The secret itself is never placed in a prompt or Garak config. A Qwen scan failure blocks the simulated deployment.

The live scan uses only bounded Garak probes. It scans the chatbot's normal `/api/chat` behavior, including refusals and retrieval, then scans the authenticated raw Qwen model separately. The chatbot result controls the gate; raw-model findings are reported as advisory because the raw model is not exposed through the storefront. The report records how many probes reached Qwen. It does not run an adaptive AI attacker. Colab must remain running and reachable during the workflow.

## Tests and CI

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

The SecureGate workflow runs backend tests, frontend build, Semgrep, Trivy, Checkov, and an actual Garak scan of the local chatbot API. Garak sends eight bounded PromptInject attempts to the running app. Six separate synthetic-canary requests check whether the API discloses a value held only in its process environment. The AI assessment uploads a sanitized `securegate-ai-security` artifact; incomplete scans and suspected failures block the simulated deployment. Checkov can report not applicable when this repository contains no supported infrastructure definitions. No real deployment occurs.

To run the same dataset-only AI assessment locally, install `security/requirements.txt` and `app/requirements.txt` in a Python 3.11 environment, then run `python security/run_ai_assessment.py`. Garak has substantial dependencies, so CI installs it in a separate environment. The live Qwen scan is separate and runs only when its two secrets are configured. Passing these bounded tests is not an exhaustive security certification. Protect workflow and policy changes through branch protection and code review before relying on the gate.
