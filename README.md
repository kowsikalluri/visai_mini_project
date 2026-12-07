# LeadFlow: synthetic lead cleanup and draft review

A small, local demo of a lead-operations workflow. It validates and normalizes a deliberately messy CSV, merges repeated email addresses, mock-enriches the survivors, stores them in SQLite, and drafts emails in `pending_approval` status. It never sends email.

## Quick start

```powershell
cd leadflow
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python generate_data.py
streamlit run app.py
```

Open the local Streamlit URL, then select **Run pipeline**. The bundled `data/leads.csv` contains 102 fully synthetic rows (88 base leads, 12 repeated leads, and 2 invalid records). Recreate it at any time with `python generate_data.py`.

## What it demonstrates

- **Validation:** trims fields, normalizes casing and phones, checks email, and cleans website URLs.
- **Duplicate handling:** groups by normalized email and fills blank fields from repeated rows.
- **Enrichment:** deterministic mock function assigns a broad industry segment and email domain.
- **Storage:** SQLite `leads` and `failures` tables in `data/leads.db`.
- **Drafts:** optional OpenAI Responses API (`OPENAI_API_KEY`) or local fallback. Every stored draft has `email_status = pending_approval`.
- **Observability:** structured log messages and row-level failure records in SQLite; application logs in `leadflow.log`.
- **Dashboard:** input count, stored leads, duplicate count, failures, draft previews, and rejection details.

To enable the optional LLM, set `OPENAI_API_KEY` in the environment before starting Streamlit. Set `OPENAI_MODEL` to override the default. If the API fails, the pipeline logs the error and uses a clearly marked fallback draft.

## Notes and limitations

All names, companies, and contact details are invented; reserved example/test domains are used. Enrichment is mock data, not a third-party API. Each run rebuilds database rows and failure records from the current CSV. The duplicate count is available for that run in the dashboard session. Review drafts before any real use.

## GitHub

Create an empty repository on GitHub, then run from this directory:

```powershell
git init
git add .
git commit -m "Build LeadFlow synthetic lead pipeline"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```
