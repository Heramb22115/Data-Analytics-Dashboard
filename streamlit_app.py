import os
import time
import pandas as pd
import requests
import streamlit as st


def get_api_url() -> str:
    try:
        url = st.secrets.get("API_BASE_URL", "")
    except Exception:
        url = ""
    return (url or os.getenv("API_BASE_URL", "http://127.0.0.1:8000")).rstrip("/")


API_URL = get_api_url()

st.set_page_config(page_title="MetricLens", layout="wide")
st.title("MetricLens")


def wake_api(attempts: int = 3) -> bool:
    for _ in range(attempts):
        try:
            r = requests.get(f"{API_URL}/health", timeout=20)
            if r.ok:
                return True
        except requests.RequestException:
            time.sleep(2)
    return False


if st.button("Wake API / Check Health"):
    with st.spinner("Waking Render API..."):
        if wake_api():
            st.success("API is online")
        else:
            st.error("API did not respond yet")

uploaded = st.file_uploader("Upload CSV or XLSX", type=["csv", "xlsx"])
if uploaded and st.button("Upload Dataset"):
    with st.spinner("Uploading and profiling..."):
        res = requests.post(
            f"{API_URL}/datasets/upload",
            files={"file": (uploaded.name, uploaded.getvalue())},
            timeout=90,
        )
    if res.ok:
        st.success(f"Uploaded: {res.json()['dataset_id']}")
    else:
        st.error(res.text)

try:
    datasets_res = requests.get(f"{API_URL}/datasets", timeout=25)
    datasets = datasets_res.json() if datasets_res.ok else []
except requests.RequestException:
    datasets = []
    st.warning("API may be spinning up on Render; click 'Wake API / Check Health'.")

if datasets:
    options = {f"{d['name']} ({d['row_count']} rows)": d["id"] for d in datasets}
    selected_label = st.selectbox("Select Dataset", list(options.keys()))
    dataset_id = options[selected_label]
    question = st.text_input("Investigation Question", "Why did revenue change last period?")

    if st.button("Run Investigation"):
        start_res = requests.post(
            f"{API_URL}/investigations",
            json={"dataset_id": dataset_id, "question": question},
            timeout=25,
        )
        inv_id = start_res.json()["investigation_id"]
        box = st.empty()
        for _ in range(90):
            info = requests.get(f"{API_URL}/investigations/{inv_id}", timeout=25).json()
            status = info["status"]
            box.info(f"Status: {status}")
            if status in ("completed", "failed"):
                if status == "completed":
                    report = info.get("report_json") or {}
                    summary = report.get("summary", {})
                    st.subheader("Executive Summary")
                    st.write(summary.get("executive_summary", summary.get("raw_summary", "")))

                    ev = info.get("evidence_json") or {}
                    series = (ev.get("period_comparison") or {}).get("series") or []
                    if series:
                        st.subheader("Period Trend")
                        st.line_chart(pd.DataFrame(series).set_index("period")["value"])

                    segs = ev.get("segments") or []
                    if segs:
                        st.subheader("Top Segment Contributors")
                        st.dataframe(pd.DataFrame(segs), use_container_width=True)
                else:
                    st.error(info.get("error_message", "Investigation failed"))
                break
            time.sleep(2)