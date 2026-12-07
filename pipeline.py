"""Validate, deduplicate, mock-enrich and persist leads; draft email for review."""
from __future__ import annotations
import csv, json, logging, os, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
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

def draft_email(lead: dict, client=None) -> str:
    """Draft one grounded email with the OpenAI Responses API; never send it."""
    if client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured; no ChatGPT draft was created")
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
    context = {key: lead.get(key) for key in (
        "first_name", "last_name", "email", "company", "title", "website", "source",
        "industry", "company_domain", "enrichment_source",
    )}
    response = client.responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        instructions=(
            "You write a concise, relevant first-touch B2B email for a human to review. "
            "Use only the supplied lead facts. Do not invent company activity, personal details, "
            "prior contact, results, or product claims. Keep the body under 100 words, friendly, "
            "professional, and low-pressure. Return a subject line followed by a blank line and body."
        ),
        input="Draft an email for this lead using the supplied verified and mock-enriched details:\n"
              + json.dumps(context, ensure_ascii=False),
    )
    draft = response.output_text.strip()
    if not draft:
        raise RuntimeError("OpenAI returned an empty email draft")
    return draft

def write_draft_file(run_id: str, stats: dict, drafted: list[dict], draft_errors: list[dict]) -> Path:
    """Save all successful drafts and per-lead generation errors in one run artifact."""
    folder = BASE / "drafts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"email_drafts_{run_id}.md"
    lines = [
        "# LeadFlow email drafts", "", f"Run: `{run_id}`", "",
        f"- Input rows: {stats['input_rows']}",
        f"- Unique leads: {stats['processed']}",
        f"- Duplicates merged: {stats['duplicates_removed']}",
        f"- Drafts awaiting approval: {len(drafted)}", "",
        "> Every email below is a draft only. Review and approve it before any sending.", "",
    ]
    for lead in drafted:
        lines.extend([
            "---", "", f"## {lead['first_name']} {lead['last_name']} — {lead['company']}", "",
            f"- To: {lead['email']}",
            f"- Role: {lead['title'] or 'Not provided'}",
            f"- Industry: {lead['industry']}",
            f"- Source: {lead['source'] or 'Not provided'}",
            "- Status: `pending_approval`", "", lead["email_draft"], "",
        ])
    if draft_errors:
        lines.extend(["---", "", "## Draft generation failures", ""])
        for item in draft_errors:
            lines.append(f"- {item['email']}: {item['reason']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("draft artifact created: %s", path)
    return path

def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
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
    stats = {"input_rows": 0, "valid_rows": 0, "duplicates_removed": 0, "processed": 0, "drafted": 0, "failures": 0}
    conn = None
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    drafted = []
    draft_errors = []
    failures_to_store = []
    leads_to_store = []
    try:
        winners: dict[str, tuple[dict, int]] = {}
        with Path(csv_path).open(newline="", encoding="utf-8-sig") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                stats["input_rows"] += 1
                lead, error = normalize(row, row_num)
                if error:
                    failures_to_store.append((row_num, row.get("email", ""), error))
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
        client = None
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
        else:
            reason = "OPENAI_API_KEY is not configured; add it to .env to create ChatGPT drafts"
            logger.error(reason)
            draft_errors.append({"email": "All leads", "reason": reason})
            failures_to_store.append((None, "", reason))
            stats["failures"] += 1
        stopped_status = None
        for lead, row_num in winners.values():
            enriched = {**lead, **mock_enrich(lead)}
            draft = ""
            email_status = "draft_failed"
            if client:
                if stopped_status is not None:
                    reason = f"draft skipped after OpenAI returned HTTP {stopped_status}"
                    draft_errors.append({"email": lead.get("email", ""), "reason": reason})
                    failures_to_store.append((row_num, lead.get("email", ""), reason))
                    stats["failures"] += 1
                else:
                    try:
                        draft = draft_email(enriched, client=client)
                        email_status = "pending_approval"
                        drafted.append({**enriched, "email_draft": draft})
                        stats["drafted"] += 1
                    except Exception as exc:
                        reason = f"draft error: {type(exc).__name__}: {exc}"
                        draft_errors.append({"email": lead.get("email", ""), "reason": reason})
                        failures_to_store.append((row_num, lead.get("email", ""), reason))
                        stats["failures"] += 1
                        logger.exception("email draft failed: %s", lead.get("email"))
                        status_code = getattr(exc, "status_code", None)
                        if status_code in (401, 403, 429):
                            stopped_status = status_code
            leads_to_store.append({
                **enriched,
                "email_draft": draft,
                "email_status": email_status,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
        stats["processed"] = len(leads_to_store)
        conn = connect()
        conn.execute("DELETE FROM leads")
        conn.execute("DELETE FROM failures")
        for row_num, email, reason in failures_to_store:
            conn.execute(
                "INSERT INTO failures(row_num,email,reason,created_at) VALUES(?,?,?,?)",
                (row_num, email, reason, datetime.now(timezone.utc).isoformat()),
            )
        conn.executemany("""INSERT INTO leads(email,first_name,last_name,company,title,phone,website,source,industry,company_domain,enrichment_source,email_draft,email_status,updated_at)
        VALUES(:email,:first_name,:last_name,:company,:title,:phone,:website,:source,:industry,:company_domain,:enrichment_source,:email_draft,:email_status,:updated_at)""", leads_to_store)
        draft_path = write_draft_file(run_id, stats, drafted, draft_errors)
        stats["draft_file"] = str(draft_path)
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
    if not path.exists():
        return {
            "processed": 0,
            "duplicates_removed": 0,
            "failures": 0,
            "input_rows": 0,
            "valid_rows": 0,
            "drafted": 0,
            "draft_file": "",
            "pending_approval": 0,
            "approved": 0,
        }, [], []
    conn = sqlite3.connect(path, timeout=30); conn.row_factory = sqlite3.Row
    leads = [dict(r) for r in conn.execute("SELECT * FROM leads ORDER BY company, first_name")]
    failures = [dict(r) for r in conn.execute("SELECT * FROM failures ORDER BY id")]
    row = conn.execute("SELECT payload FROM run_stats WHERE id=1").fetchone()
    saved_stats = json.loads(row[0]) if row else {}
    conn.close()
    return {"processed": len(leads), "duplicates_removed": saved_stats.get("duplicates_removed", 0), "failures": len(failures), "input_rows": saved_stats.get("input_rows", 0), "valid_rows": saved_stats.get("valid_rows", 0), "drafted": saved_stats.get("drafted", 0), "draft_file": saved_stats.get("draft_file", ""), "pending_approval": sum(r["email_status"] == "pending_approval" for r in leads), "approved": sum(r["email_status"] == "approved" for r in leads)}, leads, failures

def approve_draft(email: str, db_path: Path | str | None = None) -> bool:
    """Record human approval; this function does not send email."""
    path = Path(db_path) if db_path else DB_PATH
    if not path.exists():
        return False
    conn = sqlite3.connect(path, timeout=30)
    cursor = conn.execute("UPDATE leads SET email_status='approved' WHERE email=? AND email_status='pending_approval' AND email_draft != ''", (email,))
    conn.commit()
    changed = cursor.rowcount == 1
    conn.close()
    if changed:
        logger.info("draft approved by human: %s", email)
    return changed

