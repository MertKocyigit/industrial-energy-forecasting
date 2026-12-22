"""Start from the repository root with streamlit run app/streamlit_app.py."""

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import PackageError
from app.render import APP, ROOT, payload

st.set_page_config(
    page_title="Steelworks · Day-ahead energy", layout="wide", initial_sidebar_state="collapsed"
)
st.html("""<style>
[data-testid="stAppViewContainer"], [data-testid="stApp"] {background:#f3f6f7}
[data-testid="stHeader"] {background:transparent;height:0;pointer-events:none}
[data-testid="stToolbar"] {display:none}
[data-testid="stMainBlockContainer"] {padding:0;max-width:none}
</style>""")
panel = st.components.v2.component(
    "steel_dashboard",
    html=(APP / "panel.html").read_text(encoding="utf8"),
    css=(APP / "style.css").read_text(encoding="utf8"),
    js="export default function({parentElement, data: archive}) {\n"
    + (APP / "panel.js").read_text(encoding="utf8")
    + "\nreturn () => observer.disconnect();\n}",
)
try:
    panel(data=payload(ROOT / "demo"), key="archive")
except PackageError as exc:
    st.error(f"Cannot open the forecast archive. {exc}")
