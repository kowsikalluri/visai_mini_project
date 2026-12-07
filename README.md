# LeadFlow: synthetic lead cleanup and email review

A local lead-operations demo. It validates a deliberately messy CSV, merges repeated email addresses, mock-enriches the survivors, saves them in SQLite, and asks the OpenAI API to draft a relevant first-touch email for each unique lead. Drafts are saved to one timestamped Markdown file per run and wait for human approval. The app does not send email.

## Quick start

```powershell
cd leadflow
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add your API key to `.env`:

```text
OPENAI_API_KEY=your-key-here
OPENAI_MODEL=gpt-4.1-mini
```

Then run:

```powershell
.\.venv\Scripts\python.exe generate_data.py
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the local Streamlit URL and choose **Run pipeline**. The bundled `data/leads.csv` contains 102 synthetic rows (88 base leads, 12 repeated leads, and two invalid records). Each unique valid lead results in an OpenAI API request, so a run may incur API usage charges.

## Dashboard

- **Overview:** pipeline counts, lead-journey bar chart, email-status donut chart, industry chart, and failure chart.
- **Draft review:** inspect a lead-specific email, then click **Approve & download .txt** to download that draft and record human approval. Approved drafts can be downloaded again. Approval never sends the email.
- **Data quality:** browse normalized leads and row-level failures.
- **Run files:** download the latest timestamped Markdown draft file.

## Workflow details

- **Validation:** trims fields, normalizes names/email/phone, checks required contact fields, and cleans website URLs.
- **Deduplication:** groups by normalized email and fills blanks from repeated records.
- **Enrichment:** a deterministic mock function adds a broad industry segment and email domain.
- **Drafting:** OpenAI Responses API receives only normalized lead fields and mock-enrichment details. The prompt instructs the model to use supplied facts and avoid invented claims. Configure `OPENAI_API_KEY` in `.env`; there is no templated fallback. API errors are logged and stored as failures.
- **Draft artifacts:** each run creates `drafts/email_drafts_<UTC timestamp>.md`, containing every successful draft, recipient/context, approval status, and any generation errors. Drafts are excluded from Git by `.gitignore` because they contain lead data.
- **Storage:** SQLite `data/leads.db` stores leads, `pending_approval`/`approved` status, run metrics, and failures. A new run rebuilds the lead and failure tables from the current CSV.
- **Logging:** application events are written to `leadflow.log`.

All sample names, companies, and contacts are invented; reserved example/test domains are used. Enrichment is mock data, not a third-party API. Approval is recorded for review only; sending remains a separate manual step.

## GitHub

From this directory, initialize a repository and push it to a new GitHub repository:

```powershell
git init
git add .
git commit -m "Build LeadFlow synthetic lead pipeline"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```
