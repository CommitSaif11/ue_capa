"""
streamlit_prism.py
PRISM AI - UE Capability Parser Dashboard
Reconstructed version
"""

import streamlit as st
import requests
import json
from typing import Optional

# ====================== CONFIG ======================
BACKEND_URL = "http://127.0.0.1:8000"   # Change if your backend runs on different port

st.set_page_config(
    page_title="PRISM AI - UE Capability Parser",
    page_icon="📡",
    layout="wide"
)

st.title("📡 PRISM AI - UE Capability Parser")
st.markdown("Upload a UE Capability log file to get structured parsing + AI analysis")

# ====================== FILE UPLOAD ======================
uploaded_file = st.file_uploader(
    "Upload UE Capability Log (.txt)",
    type=["txt"]
)

if uploaded_file is not None:
    with st.spinner("Uploading and processing file... This may take some time"):
        try:
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "text/plain")}
            response = requests.post(f"{BACKEND_URL}/upload", files=files, timeout=180)

            if response.status_code == 200:
                data = response.json()
                st.success("File processed successfully!")

                # ====================== METRICS ======================
                col1, col2, col3, col4 = st.columns(4)

                with col1:
                    st.metric("RAT Type", data.get("rat_type", "Unknown").upper())

                with col2:
                    confidence = data.get("ai_confidence") or data.get("metadata", {}).get("ai_confidence") or 0
                    st.metric("AI Confidence", f"{confidence:.2f}")

                with col3:
                    st.metric("Validation", data.get("ai_validation", "N/A"))

                with col4:
                    st.metric("Decision", data.get("decision", "N/A").title())

                st.divider()

                # ====================== AI SUMMARY ======================
                st.subheader("🧠 AI Summary")
                ai_summary = data.get("ai_summary") or data.get("metadata", {}).get("ai_summary")
                if ai_summary:
                    st.info(ai_summary)
                else:
                    st.warning("No AI summary generated.")

                # ====================== FLAGS / ANOMALIES ======================
                flags = data.get("flags", [])
                anomalies = data.get("ai_anomalies", [])

                if flags or anomalies:
                    st.subheader("⚠️ Issues Detected")
                    all_issues = flags + anomalies
                    for issue in all_issues:
                        st.warning(issue)

                # ====================== DETAILED TABS ======================
                tab1, tab2, tab3, tab4 = st.tabs(["Summary", "LTE Bands", "NR Bands", "Raw JSON"])

                with tab1:
                    st.write("### Overall Summary")
                    summary = data.get("summary", {})
                    st.json(summary)

                    st.write("### Metadata")
                    st.json(data.get("metadata", {}))

                with tab2:
                    st.write("### LTE Bands")
                    lte_bands = data.get("lteBands", [])
                    if lte_bands:
                        st.dataframe(lte_bands)
                    else:
                        st.info("No LTE bands found.")

                with tab3:
                    st.write("### NR Bands")
                    nr_bands = data.get("nrBands", [])
                    if nr_bands:
                        st.dataframe(nr_bands)
                    else:
                        st.info("No NR bands found.")

                with tab4:
                    st.write("### Full Response JSON")
                    st.json(data)

                # ====================== DOWNLOAD ======================
                st.download_button(
                    label="Download Full JSON",
                    data=json.dumps(data, indent=2),
                    file_name=f"{uploaded_file.name}_result.json",
                    mime="application/json"
                )

            else:
                st.error(f"Error from backend: {response.status_code}")
                st.text(response.text)

        except requests.exceptions.ConnectionError:
            st.error("Cannot connect to backend. Make sure the FastAPI server is running on port 8000.")
        except Exception as e:
            st.error(f"An error occurred: {str(e)}")

else:
    st.info("Please upload a UE Capability `.txt` file to begin.")

# ====================== SIDEBAR ======================
with st.sidebar:
    st.header("About")
    st.markdown("""
    **PRISM AI Dashboard**
    
    - Rule-based parsing
    - Local LLM (Ollama + Qwen)
    - Semantic Validation
    - Human-readable reports
    """)
    st.markdown("---")
    st.markdown("Make sure the backend is running before uploading.")