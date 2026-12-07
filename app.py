"""LeadFlow dashboard for pipeline health and human email review."""
from collections import Counter
from pathlib import Path
import re

import streamlit as st
from pipeline import approve_draft, read_dashboard, run_pipeline

def render_horizontal_bars(rows, category, value, color):
    st.vega_lite_chart(spec={
        "data": {"values": rows},
        "mark": {"type": "bar", "cornerRadiusEnd": 5, "color": color},
        "encoding": {
            "x": {"field": value, "type": "quantitative", "title": "Count"},
            "y": {"field": category, "type": "nominal", "sort": "-x", "title": None},
            "tooltip": [{"field": category}, {"field": value}],
        }, "height": max(150, 44 * len(rows)),
    }, use_container_width=True)

st.set_page_config(page_title="LeadFlow | Lead operations", page_icon="📬", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1440px;}
[data-testid="stMetric"] {background: #f4f7fb; padding: 16px 18px; border-radius: 12px; border: 1px solid #e6ebf2;}
[data-testid="stMetricLabel"] p {font-size: .9rem;}
</style>
""", unsafe_allow_html=True)

st.title("📬 LeadFlow")
st.caption("A clear view of your lead pipeline, data quality, and emails waiting for human review.")

left, right = st.columns([1, 4], vertical_alignment="center")
with left:
    run_clicked = st.button("▶ Run pipeline", type="primary", use_container_width=True)
with right:
    st.caption("Runs validation, merges duplicates, mock-enriches leads, then asks ChatGPT to draft each email.")

if run_clicked:
    try:
        with st.spinner("Processing leads and creating email drafts with ChatGPT…"):
            run_stats = run_pipeline()
        st.session_state["last_run"] = run_stats
        if run_stats["drafted"]:
            st.success(f"Run complete: {run_stats['drafted']} email drafts are ready for your review.")
        else:
            st.warning("Lead processing finished, but ChatGPT created no drafts. Add OPENAI_API_KEY to .env, then run again.")
    except Exception as exc:
        st.error(f"Pipeline could not finish: {exc}")

stats, leads, failures = read_dashboard()
last_run = st.session_state.get("last_run", {})
if last_run:
    stats.update({key: value for key, value in last_run.items() if key in ("input_rows", "valid_rows", "duplicates_removed", "drafted", "draft_file", "failures")})

if not stats["input_rows"]:
    st.info("Choose **Run pipeline** to process the bundled sample leads.")
if stats["failures"] and not stats["drafted"] and any("OPENAI_API_KEY" in r["reason"] for r in failures):
    st.warning("Some records failed. If the failures mention OPENAI_API_KEY, copy .env.example to .env and add your key.")

st.subheader("Pipeline snapshot")
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Rows received", stats["input_rows"])
m2.metric("Unique leads", stats["processed"])
m3.metric("Duplicates merged", stats["duplicates_removed"])
m4.metric("Drafts ready", stats.get("drafted", 0))
m5.metric("Failures", stats["failures"])

overview, review, quality, run_files = st.tabs(["📊 Overview", "✉️ Draft review", "🧹 Data quality", "📁 Run files"])

with overview:
    chart_a, chart_b = st.columns(2)
    with chart_a:
        st.markdown("#### Lead journey")
        stage_data = [
            {"Stage": "Input", "Leads": stats["input_rows"]},
            {"Stage": "Valid", "Leads": stats.get("valid_rows", stats["input_rows"])},
            {"Stage": "Unique", "Leads": stats["processed"]},
            {"Stage": "Drafted", "Leads": stats.get("drafted", 0)},
            {"Stage": "Approved", "Leads": stats.get("approved", 0)},
        ]
        st.vega_lite_chart(spec={
            "data": {"values": stage_data},
            "mark": {"type": "bar", "cornerRadiusEnd": 5, "color": "#4776d0"},
            "encoding": {
                "x": {"field": "Stage", "type": "nominal", "sort": ["Input", "Valid", "Unique", "Drafted", "Approved"], "axis": {"labelAngle": 0}},
                "y": {"field": "Leads", "type": "quantitative", "title": "Number of leads"},
                "tooltip": [{"field": "Stage"}, {"field": "Leads"}],
            }, "height": 270,
        }, use_container_width=True)
    with chart_b:
        st.markdown("#### Email approval status")
        approval_data = [
            {"Status": "Needs review", "Count": stats["pending_approval"]},
            {"Status": "Approved", "Count": stats.get("approved", 0)},
            {"Status": "Draft failed", "Count": sum(r["email_status"] == "draft_failed" for r in leads)},
        ]
        approval_data = [row for row in approval_data if row["Count"] > 0]
        if approval_data:
            st.vega_lite_chart(spec={
                "data": {"values": approval_data},
                "mark": {"type": "arc", "innerRadius": 64, "outerRadius": 118},
                "encoding": {
                    "theta": {"field": "Count", "type": "quantitative"},
                    "color": {"field": "Status", "type": "nominal", "scale": {"range": ["#eaa644", "#42a982", "#d96c6c"]}},
                    "tooltip": [{"field": "Status"}, {"field": "Count"}],
                }, "height": 270,
            }, use_container_width=True)
        else:
            st.info("Approval chart will appear after drafts are created.")

    chart_c, chart_d = st.columns(2)
    with chart_c:
        st.markdown("#### Leads by industry")
        industry_counts = Counter(r["industry"] or "Unclassified" for r in leads)
        if industry_counts:
            render_horizontal_bars([{"Industry": name, "Leads": count} for name, count in industry_counts.items()], "Industry", "Leads", "#48a6a6")
        else:
            st.info("Industry data will appear after the first run.")
    with chart_d:
        st.markdown("#### Failures by reason")
        reason_counts = Counter(r["reason"].split(":", 1)[0] for r in failures)
        if reason_counts:
            render_horizontal_bars([{"Reason": name, "Rows": count} for name, count in reason_counts.items()], "Reason", "Rows", "#d96c6c")
        else:
            st.success("No failed rows in the latest run.")

with review:
    st.markdown("#### Email drafts")
    st.caption("ChatGPT uses each lead’s normalized fields and enrichment context. Drafts are never sent automatically.")
    available = [r for r in leads if r["email_draft"]]
    if not available:
        st.info("No drafts to review yet. Run the pipeline with OPENAI_API_KEY configured in your .env file.")
    else:
        awaiting = [r for r in available if r["email_status"] == "pending_approval"]
        st.write(f"**{len(awaiting)}** awaiting your approval · **{stats.get('approved', 0)}** approved")
        labels = {r["email"]: f"{r['first_name']} {r['last_name']} — {r['company']} ({r['email']})" for r in available}
        selected_email = st.selectbox("Select a draft", list(labels), format_func=labels.get)
        selected = next(r for r in available if r["email"] == selected_email)
        safe_name = re.sub(r"[^a-z0-9]+", "_", f"{selected['first_name']}_{selected['last_name']}".lower()).strip("_")
        email_text = (
            f"To: {selected['first_name']} {selected['last_name']} <{selected['email']}>\n"
            f"Company: {selected['company']}\n"
            f"Approval status: {selected['email_status']}\n\n"
            f"{selected['email_draft'].strip()}\n"
        )
        text_file_name = f"email_draft_{safe_name or 'lead'}.txt"
        detail, action = st.columns([3, 1])
        with detail:
            st.markdown(f"**To:** {selected['first_name']} {selected['last_name']} · `{selected['email']}`  \n**Company:** {selected['company']} · **Role:** {selected['title'] or 'Not provided'}")
            st.code(selected["email_draft"], language="text")
        with action:
            st.markdown("#### Human approval")
            if selected["email_status"] == "pending_approval":
                st.download_button(
                    "Approve & download .txt",
                    data=email_text,
                    file_name=text_file_name,
                    mime="text/plain",
                    type="primary",
                    use_container_width=True,
                    on_click=approve_draft,
                    args=(selected_email,),
                    key="approve_download_draft",
                )
                st.caption("Clicking downloads this draft and records your approval.")
            elif selected["email_status"] == "approved":
                st.success("Approved")
                st.caption("Approval is recorded. Sending is not configured in this demo.")
                st.download_button(
                    "Download again (.txt)",
                    data=email_text,
                    file_name=text_file_name,
                    mime="text/plain",
                    use_container_width=True,
                    key="download_approved_draft",
                )
        st.info("Approval only records your review decision. Sending remains a separate, manual step.")

with quality:
    st.markdown("#### Lead records")
    if leads:
        st.dataframe([{
            "Name": f"{r['first_name']} {r['last_name']}".strip(),
            "Email": r["email"], "Company": r["company"], "Role": r["title"],
            "Industry": r["industry"], "Source": r["source"], "Email status": r["email_status"],
        } for r in leads], use_container_width=True, hide_index=True)
    else:
        st.info("Lead details will appear after the first run.")
    st.markdown("#### Rejected rows and errors")
    if failures:
        st.dataframe([{
            "CSV row": str(r["row_num"]) if r["row_num"] is not None else "—",
            "Email": r["email"] or "—",
            "Reason": r["reason"],
            "Recorded": r["created_at"],
        } for r in failures], use_container_width=True, hide_index=True)
    else:
        st.success("No failures recorded.")

with run_files:
    st.markdown("#### Draft file from the latest run")
    draft_path = Path(stats.get("draft_file", "")) if stats.get("draft_file") else None
    if draft_path and draft_path.exists():
        st.write(f"Saved at `{draft_path.relative_to(Path(__file__).parent)}`")
        st.download_button("⬇ Download all email drafts (.md)", data=draft_path.read_bytes(), file_name=draft_path.name, mime="text/markdown", type="primary")
    else:
        st.info("The pipeline creates one timestamped Markdown file containing all drafts each time it runs.")
    st.markdown("""#### What happens on each run
1. Clean, validate, and merge the CSV leads.
2. Add mock company enrichment and save lead records in SQLite.
3. Call the OpenAI Responses API once per unique lead to write a personalized, fact-grounded draft.
4. Save drafts to `drafts/email_drafts_<run timestamp>.md` with `pending_approval` status.

No email-sending integration is enabled. Your approval is recorded in the dashboard; sending remains manual.""")
