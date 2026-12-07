"""LeadFlow local review dashboard."""
import streamlit as st
from pipeline import run_pipeline, read_dashboard

st.set_page_config(page_title="LeadFlow", page_icon="📬", layout="wide")
st.title("📬 LeadFlow")
st.caption("Synthetic lead cleanup, enrichment, and draft review. Nothing is ever sent.")

if st.button("Run pipeline", type="primary"):
    try:
        stats = run_pipeline()
        st.session_state["stats"] = stats
        st.success(f"Processed {stats['processed']} leads; removed {stats['duplicates_removed']} duplicates; recorded {stats['failures']} failures.")
    except Exception as exc:
        st.error(f"Pipeline failed: {exc}")

stats, leads, failures = read_dashboard()
last = st.session_state.get("stats", {})
if last:
    stats["duplicates_removed"] = last.get("duplicates_removed", stats["duplicates_removed"])
    stats["input_rows"] = last.get("input_rows", stats["input_rows"])
c1,c2,c3,c4 = st.columns(4)
c1.metric("Input rows", stats["input_rows"])
c2.metric("Unique leads stored", stats["processed"])
c3.metric("Duplicates removed", stats["duplicates_removed"])
c4.metric("Failures", stats["failures"])
st.metric("Email drafts awaiting approval", stats["pending_approval"])

tab1, tab2, tab3 = st.tabs(["Leads & drafts", "Failures", "About"])
with tab1:
    if leads:
        st.dataframe([{k: r[k] for k in ("first_name", "last_name", "email", "company", "title", "industry", "email_status")} for r in leads], use_container_width=True, hide_index=True)
        selected = st.selectbox("Preview draft", options=[r["email"] for r in leads])
        st.code(next(r["email_draft"] for r in leads if r["email"] == selected), language="text")
        st.info("Drafts are saved as pending_approval. This demo does not send email.")
    else: st.info("No leads yet. Click Run pipeline to process the sample CSV.")
with tab2:
    st.dataframe(failures, use_container_width=True, hide_index=True) if failures else st.success("No failures recorded.")
with tab3:
    st.markdown("""**Flow:** synthetic CSV → validation and normalization → email-key deduplication/merge → mock enrichment → SQLite → draft-only email review.

Configure `OPENAI_API_KEY` to generate drafts with OpenAI. The deterministic local fallback keeps the demo runnable without credentials. Logs are written to `leadflow.log`.""")
