"""Validate, deduplicate, mock-enrich and persist leads; draft email for review."""
from __future__ import annotations
import csv, json, logging, os, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).parent
DATA = BASE / "data"
DB_PATH = Path(os.getenv("LEADFLOW_DB", str(DATA / "leads.db")))
CSV_PATH = Path(os.getenv("LEADFLOW_CSV", str(DATA / "leads.csv")))
LOG_PATH = BASE / "leadflow.log"
logger = logging.getLogger("leadflow")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
FIELDS = ("first_name", "last_name", "email", "company", "title", "phone", "website", "source")

def normalize(row: dict[str, str], row_num: int) -> tuple[dict | None, str | None]:
    """Normalize names/email/phone/URL and validate fields needed to contact a lead."""
    clean = {k: (row.get(k) or "").strip() for k in FIELDS}
    clean["email"] = clean["email"].lower()
    clean["first_name"] = clean["first_name"].title()
    clean["last_name"] = clean["last_name"].title()
    clean["company"] = clean["company"].strip()
    clean["phone"] = re.sub(r"[^\d+]", "", clean["phone"])
    if not clean["email"]:
        return None, "missing email"
    if not EMAIL_RE.match(clean["email"]):
        return None, "invalid email"
    if not clean["first_name"] or not clean["company"]:
        return None, "missing first name or company"
    if clean["website"]:
        url = clean["website"]
        if not re.match(r"^https?://", url, re.I): url = "https://" + url
        parsed = urlparse(url)
        if not parsed.hostname or "." not in parsed.hostname:
            logger.warning("row=%d invalid website removed", row_num)
            clean["website"] = ""
        else:
            clean["website"] = url.lower().rstrip("/")
    return clean, None

def mock_enrich(lead: dict) -> dict:
    """Predictable mock API: infer segment and company domain without network calls."""
    company = lead["company"].lower()
    segment = "Technology" if any(x in company for x in ("labs", "systems", "cloud", "robotics", "analytics")) else "Business services"
    domain = lead["email"].split("@", 1)[1]
    return {"industry": segment, "company_domain": domain, "enrichment_source": "mock-v1"}

def draft_email(lead: dict) -> str:
    """Use OpenAI when configured; otherwise provide a safe deterministic draft."""
    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            response = client.responses.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
                input=f"Write a concise, friendly first-touch B2B email (under 90 words). Do not invent facts or make claims. Address {lead['first_name']} at {lead['company']}; mention their role only if present ({lead['title']}). Add a low-pressure question. Return only subject and email body.",
            )
            return response.output_text.strip()
        except Exception as exc:
            logger.exception("LLM draft failed for %s; using fallback", lead["email"])
            return f"Subject: A quick introduction\n\nHi {lead['first_name']},\n\nI came across {lead['company']} and wanted to introduce myself. Would you be open to a short conversation about your current priorities?\n\nBest,\nYour Name\n\n[Fallback draft: LLM error: {type(exc).__name__}]"
    return f"Subject: A quick introduction\n\nHi {lead['first_name']},\n\nI came across {lead['company']} and wanted to introduce myself. Would you be open to a short conversation about your current priorities?\n\nBest,\nYour Name"

def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS leads (
      email TEXT PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT, company TEXT NOT NULL,
      title TEXT, phone TEXT, website TEXT, source TEXT, industry TEXT, company_domain TEXT,
      enrichment_source TEXT, email_draft TEXT, email_status TEXT NOT NULL DEFAULT 'pending_approval',
      updated_at TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS failures (
      id INTEGER PRIMARY KEY AUTOINCREMENT, row_num INTEGER, email TEXT, reason TEXT NOT NULL,
      created_at TEXT NOT NULL)""")
    conn.execute("CREATE TABLE IF NOT EXISTS run_stats (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
    conn.commit()
    return conn

def run_pipeline(csv_path: Path | str = CSV_PATH, db_path: Path | str | None = None) -> dict:
    global DB_PATH
    if db_path is not None: DB_PATH = Path(db_path)
    stats = {"input_rows": 0, "valid_rows": 0, "duplicates_removed": 0, "processed": 0, "failures": 0}
    conn = None
    try:
        conn = connect()
        # Each run reflects the current input, removing stale records/failures from prior runs.
        conn.execute("DELETE FROM leads")
        conn.execute("DELETE FROM failures")
        winners: dict[str, tuple[dict, int]] = {}
        with Path(csv_path).open(newline="", encoding="utf-8-sig") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                stats["input_rows"] += 1
                lead, error = normalize(row, row_num)
                if error:
                    conn.execute("INSERT INTO failures(row_num,email,reason,created_at) VALUES(?,?,?,?)", (row_num, row.get("email", ""), error, datetime.now(timezone.utc).isoformat()))
                    stats["failures"] += 1
                    logger.warning("row=%d rejected: %s", row_num, error)
                    continue
                stats["valid_rows"] += 1
                key = lead["email"]
                if key in winners:
                    stats["duplicates_removed"] += 1
                    existing, _ = winners[key]
                    winners[key] = ({k: (lead[k] or existing[k]) for k in FIELDS}, row_num)
                else:
                    winners[key] = (lead, row_num)
        for lead, row_num in winners.values():
            try:
                enriched = {**lead, **mock_enrich(lead)}
                draft = draft_email(enriched)
                conn.execute("""INSERT INTO leads(email,first_name,last_name,company,title,phone,website,source,industry,company_domain,enrichment_source,email_draft,email_status,updated_at)
                VALUES(:email,:first_name,:last_name,:company,:title,:phone,:website,:source,:industry,:company_domain,:enrichment_source,:email_draft,'pending_approval',:updated_at)""", {**enriched, "email_draft": draft, "updated_at": datetime.now(timezone.utc).isoformat()})
                stats["processed"] += 1
            except Exception as exc:
                conn.execute("INSERT INTO failures(row_num,email,reason,created_at) VALUES(?,?,?,?)", (row_num, lead.get("email", ""), f"processing error: {type(exc).__name__}: {exc}", datetime.now(timezone.utc).isoformat()))
                stats["failures"] += 1
                logger.exception("record processing failed: %s", lead.get("email"))
        conn.commit()
        conn.execute("INSERT OR REPLACE INTO run_stats(id,payload) VALUES(1,?)", (json.dumps(stats),))
        conn.commit()
        logger.info("pipeline completed: %s", json.dumps(stats))
    except Exception:
        if conn: conn.rollback()
        logger.exception("pipeline failed")
        raise
    finally:
        if conn: conn.close()
    return stats

def read_dashboard(db_path: Path | str | None = None) -> tuple[dict, list[dict], list[dict]]:
    path = Path(db_path) if db_path else DB_PATH
    if not path.exists(): return {"processed": 0, "duplicates_removed": 0, "failures": 0, "input_rows": 0, "pending_approval": 0}, [], []
    conn = sqlite3.connect(path); conn.row_factory = sqlite3.Row
    leads = [dict(r) for r in conn.execute("SELECT * FROM leads ORDER BY company, first_name")]
    failures = [dict(r) for r in conn.execute("SELECT * FROM failures ORDER BY id")]
    row = conn.execute("SELECT payload FROM run_stats WHERE id=1").fetchone()
    saved_stats = json.loads(row[0]) if row else {}
    conn.close()
    return {"processed": len(leads), "duplicates_removed": saved_stats.get("duplicates_removed", 0), "failures": len(failures), "input_rows": saved_stats.get("input_rows", 0), "pending_approval": sum(r["email_status"] == "pending_approval" for r in leads)}, leads, failures

