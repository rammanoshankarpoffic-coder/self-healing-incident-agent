# IncidentIQ — Reproducible Demonstration Script

## Prerequisites
```cmd
cd C:\Users\ramma\self-healing-incident-agent
copy .env.example .env
:: Edit .env and set GEMINI_API_KEY=<your-key> (or LLM_PROVIDER=ollama)
.venv\Scripts\pip install -r requirements.txt
```

## Step 1: Run a CLI Investigation
```cmd
.venv\Scripts\python.exe -m src.agent --incident sample_incidents\inc_005_service_account_403 --out output\demo_inc_005
```
**Expected Output:**
- `CAUSE`: Service account rotation changed `ingest_events` to `sa-ingest-v2` without updating `config/iam_bindings.yaml`.
- `STATUS`: `pending_human_decision`
- `RECOMMEND`: `permission_change -> config/iam_bindings.yaml (NOT APPLIED)`
- Files generated in `output\demo_inc_005\`: `package.json`, `report.html`, `report.md`, `trace.html`, `trace.jsonl`, `usage_declaration.md`.

## Step 2: Launch the IncidentIQ Web Platform
```cmd
.venv\Scripts\python.exe -m src.web --host 127.0.0.1 --port 8080
```
Open `http://127.0.0.1:8080` in a browser:
1. **Overview:** View real investigation metrics, severity, confidence, and verification status.
2. **New Investigation:** Select `sample_incidents/inc_005_service_account_403` and click **Start Investigation** to watch live SSE stage updates.
3. **Evidence Explorer:** Inspect collected evidence IDs, coverage ratio, and prompt-injection badges.
4. **Hypothesis Analysis:** Review confirmed vs rejected hypotheses with supporting and refuting evidence IDs.
5. **Timeline & Causal Graph:** Click nodes in the SVG dependency graph to inspect supporting evidence.
6. **Investigation Reports:** Toggle between HTML and Markdown views and download `.html`, `.md`, or `.json`.
