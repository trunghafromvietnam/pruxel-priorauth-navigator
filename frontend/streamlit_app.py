"""Pruxel PriorAuth Navigator — Streamlit frontend.

Run from the project root:
    streamlit run frontend/streamlit_app.py
"""

import json
import os
import pathlib
import subprocess
import sys

import streamlit as st
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

RESULT_START = "===PRUXEL_RESULT_START==="
RESULT_END = "===PRUXEL_RESULT_END==="

STEP_INDEX = {"clinical_agent": 0, "policy_agent": 1, "decision_agent": 2}

# Enterprise line-style icons (Lucide-ish), inherit color via currentColor.
ICONS = [
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/><path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/><path d="m9 14 2 2 4-4"/></svg>',
]
STEPS = [
    ("Clinical Agent", "Reads the note, extracts structured facts"),
    ("Policy Agent", "Retrieves the payer policy via MongoDB MCP"),
    ("Decision Agent", "Checks each criterion, drafts the packet"),
]
CAPTIONS = {
    0: "Extracting clinical facts from the note…",
    1: "Querying MongoDB Atlas through the MCP server…",
    2: "Comparing against policy criteria and drafting…",
}

STATUS = {
    "ready_to_submit": ("#0F8A5F", "#E7F4EE", "Ready to Submit"),
    "submit_with_caveats": ("#B7791F", "#FBF3E3", "Submit with Caveats"),
    "not_ready": ("#C0392B", "#FBEAE8", "Not Ready"),
}
VERDICT = {"met": ("#0F8A5F", "Met"), "not_met": ("#C0392B", "Not Met"), "unclear": ("#B7791F", "Unclear")}
PRIORITY = {"high": "#C0392B", "medium": "#B7791F", "low": "#5B6B68"}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&family=Hanken+Grotesk:wght@400;500;600;700&display=swap');

#MainMenu, footer {visibility:hidden;}
.block-container {padding-top:2.4rem; max-width:1080px;}
.stApp { background: radial-gradient(1100px 480px at 82% -12%, #EFF5F2 0%, rgba(239,245,242,0) 60%), #FBFAF7; }
html, body, [class*="css"], .stApp, p, div, span, label { font-family:'Hanken Grotesk',sans-serif; color:#27403C; }
h1,h2,h3 { font-family:'Fraunces',serif !important; letter-spacing:-0.01em; color:#16312E; }
section[data-testid="stSidebar"] { background:#F6F3EC; border-right:1px solid #ECE7DF; }

.brand { font-family:'Fraunces',serif; font-size:2.15rem; font-weight:600; color:#16312E; line-height:1.1; }
.brand .accent { color:#0F6E5C; }
.brand small { display:block; font-family:'Hanken Grotesk',sans-serif; font-size:1rem; font-weight:500; color:#5B6B68; margin-top:6px; }
.synthpill { display:inline-block; margin-top:14px; background:#F4F1EA; border:1px dashed #D8CFBE; color:#7A6A4F; border-radius:999px; padding:5px 14px; font-size:.82rem; font-weight:600; }

.casecard { background:#fff; border:1px solid #ECE7DF; border-radius:12px; padding:12px 14px; margin-top:6px; }
.casecard .row { font-size:.86rem; color:#5B6B68; margin-bottom:6px; }
.casecard .note { font-size:.9rem; color:#33464; line-height:1.5; max-height:150px; overflow:auto; }
.kpill { display:inline-block; padding:2px 10px; border-radius:999px; font-size:.74rem; font-weight:700; color:#fff; }

.pipeline { display:flex; align-items:flex-start; justify-content:space-between; gap:0; margin:30px 0 4px; }
.pstep { display:flex; flex-direction:column; align-items:center; text-align:center; width:30%; animation:fadeUp .5s ease both; }
.pnode { position:relative; width:58px; height:58px; border-radius:50%; display:flex; align-items:center; justify-content:center; background:#fff; border:2px solid #E2DCD0; color:#AAA293; transition:all .45s cubic-bezier(.2,.8,.2,1); }
.pnode svg { width:25px; height:25px; }
.ptitle { font-weight:700; color:#16312E; margin-top:13px; font-size:1rem; }
.pdesc { color:#7E8B88; font-size:.82rem; line-height:1.4; margin-top:3px; max-width:190px; }
.pline { flex:1; height:3px; background:#E7E1D6; margin-top:29px; border-radius:2px; transition:background .6s ease; }
.pline.fill { background:linear-gradient(90deg,#0F8A5F,#0F6E5C); }

.pstep.pending .ptitle, .pstep.pending .pdesc { opacity:.5; }
.pstep.active .pnode { color:#0F6E5C; border-color:#0F6E5C; animation:pulse 1.7s infinite; }
.pstep.active .pnode::after { content:''; position:absolute; inset:-7px; border-radius:50%; border:3px solid transparent; border-top-color:#0F6E5C; animation:spin .9s linear infinite; }
.pstep.active .ptitle { color:#0F6E5C; }
.pstep.done .pnode { background:#0F8A5F; border-color:#0F8A5F; color:#fff; }
.pstep.done .pnode::after { content:'\\2713'; position:absolute; right:-4px; bottom:-4px; width:21px; height:21px; background:#0F8A5F; color:#fff; border:2px solid #FBFAF7; border-radius:50%; font-size:.72rem; display:flex; align-items:center; justify-content:center; }
.pcaption { text-align:center; color:#5B6B68; font-size:.92rem; margin:4px 0 6px; font-weight:500; }

@keyframes spin { to { transform:rotate(360deg); } }
@keyframes pulse { 0%{box-shadow:0 0 0 0 rgba(15,110,92,.32);} 70%{box-shadow:0 0 0 15px rgba(15,110,92,0);} 100%{box-shadow:0 0 0 0 rgba(15,110,92,0);} }
@keyframes fadeUp { from{opacity:0; transform:translateY(8px);} to{opacity:1; transform:none;} }
.fade { animation:fadeUp .5s ease both; }

.empty { text-align:center; color:#5B6B68; background:#fff; border:1px solid #ECE7DF; border-radius:14px; padding:22px 24px; max-width:560px; margin:14px auto 0; font-size:.96rem; }

.banner { border-radius:16px; padding:24px 28px; margin:16px 0 6px; }
.banner .label { font-family:'Fraunces',serif; font-size:1.7rem; font-weight:600; }
.banner .sub { font-size:.95rem; font-weight:700; opacity:.9; margin-top:2px; }
.banner .rationale { font-size:.98rem; margin-top:10px; line-height:1.55; color:#27403C; }

.tiles { display:flex; gap:14px; margin:14px 0 6px; }
.tile { flex:1; background:#fff; border:1px solid #ECE7DF; border-radius:14px; padding:16px 18px; }
.tile .tval { font-family:'Fraunces',serif; font-size:1.7rem; font-weight:600; color:#16312E; }
.tile .tlabel { color:#7E8B88; font-size:.8rem; font-weight:600; margin-top:2px; text-transform:uppercase; letter-spacing:.04em; }

.card { background:#fff; border:1px solid #ECE7DF; border-radius:14px; padding:16px 18px; margin-bottom:12px; }
.crit { font-weight:700; color:#16312E; font-size:1.02rem; }
.pill { display:inline-block; padding:2px 11px; border-radius:999px; font-size:.76rem; font-weight:700; color:#fff; }
.tag { display:inline-block; padding:1px 9px; border-radius:6px; font-size:.7rem; font-weight:700; background:#F0ECE4; color:#7A6A4F; margin-left:6px; }
.muted { color:#5B6B68; font-size:.92rem; line-height:1.5; }
.letter { background:#fff; border:1px solid #ECE7DF; border-radius:14px; padding:28px 32px; font-size:1rem; line-height:1.7; color:#27403C; white-space:pre-wrap; }
.step { background:#fff; border:1px solid #ECE7DF; border-radius:10px; padding:9px 14px; display:inline-block; margin:0 8px 8px 0; font-weight:700; color:#16312E; }
</style>
"""


@st.cache_data
def load_samples():
    cases = []
    for name, kind in (("clinical_notes.json", "Complete"), ("bad_cases.json", "Incomplete")):
        path = ROOT / "data" / name
        if path.exists():
            for c in json.loads(path.read_text(encoding="utf-8")):
                cases.append({**c, "_kind": kind})
    return cases


def stepper_html(active, done):
    parts = ['<div class="pipeline">']
    for i, (title, desc) in enumerate(STEPS):
        state = "done" if i < done else ("active" if i == active else "pending")
        parts.append(
            f'<div class="pstep {state}"><div class="pnode">{ICONS[i]}</div>'
            f'<div class="ptitle">{title}</div><div class="pdesc">{desc}</div></div>'
        )
        if i < len(STEPS) - 1:
            parts.append(f'<div class="pline {"fill" if i < done else ""}"></div>')
    parts.append('</div>')
    return "".join(parts)


def stream_run(case_id, payer, procedure, note, persist, sslot, cslot):
    payload = json.dumps({"case_id": case_id, "payer": payer, "procedure": procedure,
                          "note": note, "persist": persist})
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "core.run_case_cli"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        cwd=str(ROOT), env=env,
    )
    proc.stdin.write(payload)
    proc.stdin.close()

    sslot.markdown(stepper_html(active=0, done=0), unsafe_allow_html=True)
    cslot.markdown(f'<div class="pcaption">{CAPTIONS[0]}</div>', unsafe_allow_html=True)

    buf = []
    for line in proc.stdout:
        if line.startswith("PRUXEL_PROGRESS:"):
            idx = STEP_INDEX.get(line.split(":", 1)[1].strip())
            if idx is not None:
                sslot.markdown(stepper_html(active=idx, done=idx), unsafe_allow_html=True)
                cslot.markdown(f'<div class="pcaption">{CAPTIONS.get(idx, "")}</div>', unsafe_allow_html=True)
        else:
            buf.append(line)
    proc.wait()
    sslot.empty()
    cslot.empty()
    out = "".join(buf)
    if RESULT_START in out and RESULT_END in out:
        return json.loads(out.split(RESULT_START)[1].split(RESULT_END)[0].strip())
    raise RuntimeError(out.strip()[-1800:] or "No output from pipeline")


def render_results(result):
    decision = result["decision_report"]
    gaps = result["gap_analysis"]
    criteria_desc = {c["criterion_id"]: c["description"] for c in result["policy_requirements"]["criteria"]}

    st.markdown(stepper_html(active=None, done=3), unsafe_allow_html=True)

    color, bg, label = STATUS.get(decision["recommendation"], ("#5B6B68", "#EFEFEF", "Unknown"))
    st.markdown(
        f'<div class="banner fade" style="background:{bg}; border-left:6px solid {color};">'
        f'<div class="label" style="color:{color};">{label}</div>'
        f'<div class="sub" style="color:{color};">Approval likelihood: {decision["approval_likelihood"].title()}</div>'
        f'<div class="rationale">{decision["rationale"]}</div></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="tiles fade">'
        f'<div class="tile"><div class="tval">{gaps["readiness_score"] * 100:.0f}%</div><div class="tlabel">Readiness</div></div>'
        f'<div class="tile"><div class="tval">{gaps["required_unmet_count"]}</div><div class="tlabel">Required gaps</div></div>'
        f'<div class="tile"><div class="tval">{result["total_latency_ms"] / 1000:.1f}s</div><div class="tlabel">Runtime</div></div>'
        f'<div class="tile"><div class="tval">{len(result["agents_ran"])}</div><div class="tlabel">Agents</div></div></div>',
        unsafe_allow_html=True,
    )

    t_gaps, t_letter, t_trace = st.tabs(["Gap analysis", "Authorization letter", "Agent trace"])
    with t_gaps:
        rows = ""
        for e in gaps["evaluations"]:
            c, vlabel = VERDICT.get(e["verdict"], ("#5B6B68", e["verdict"]))
            desc = criteria_desc.get(e["criterion_id"], e["criterion_id"])
            req = '<span class="tag">required</span>' if e["is_required"] else ""
            fact = f'<div class="muted"><b>Evidence:</b> {e["supporting_fact"]}</div>' if e.get("supporting_fact") else ""
            rows += (f'<div class="card"><div><span class="crit">{desc}</span> {req}'
                     f'<span class="pill" style="background:{c}; float:right;">{vlabel}</span></div>'
                     f'{fact}<div class="muted" style="margin-top:6px;">{e["rationale"]}</div></div>')
        st.markdown(rows, unsafe_allow_html=True)
    with t_letter:
        packet = result["authorization_packet"]
        st.markdown(f'<div class="letter">{packet["letter_body"]}</div>', unsafe_allow_html=True)
        if packet.get("justifications"):
            st.markdown("##### Justifications")
            for j in packet["justifications"]:
                ev = f' ({j["evidence_ref"]})' if j.get("evidence_ref") else ""
                st.markdown(f'- {j["statement"]}{ev}')
        if packet.get("outstanding_items"):
            st.markdown("##### Outstanding items")
            for o in packet["outstanding_items"]:
                col = PRIORITY.get(o["priority"], "#5B6B68")
                st.markdown(f'<div class="card"><span class="pill" style="background:{col};">{o["priority"].upper()}</span> '
                            f'&nbsp;{o["needed"]}</div>', unsafe_allow_html=True)
    with t_trace:
        steps = " ".join(f'<span class="step">{i + 1}. {a}</span>' for i, a in enumerate(result["agents_ran"]))
        st.markdown(steps, unsafe_allow_html=True)
        st.caption(f"The Policy Agent retrieved the payer policy from MongoDB Atlas through the MongoDB "
                   f"MCP server. Total runtime: {result['total_latency_ms'] / 1000:.1f}s.")
    with st.expander("Raw extraction & policy (debug)"):
        st.json({"clinical": result["clinical_extraction"], "policy": result["policy_requirements"]})


# --- app --------------------------------------------------------------------

st.set_page_config(page_title="Pruxel PriorAuth Navigator", page_icon="\U0001FA7A",
                   layout="wide", initial_sidebar_state="expanded")
st.markdown(CSS, unsafe_allow_html=True)

st.markdown(
    '<div class="brand">Pruxel <span class="accent">PriorAuth Navigator</span>'
    '<small>Automated prior-authorization preparation for clinical staff</small></div>'
    '<span class="synthpill">&#9888;&#65039; Demo uses synthetic data only — not for clinical use</span>',
    unsafe_allow_html=True,
)

with st.sidebar:
    st.markdown("### New case")
    samples = load_samples()
    mode = st.radio("Input", ["Sample case", "Custom"], horizontal=True)
    if mode == "Sample case" and samples:
        options = {f'{c["case_id"]} · {c["procedure"]}': c for c in samples}
        picked = options[st.selectbox("Choose a case", list(options))]
        case_id, payer = picked["case_id"], picked["payer"]
        procedure, note = picked["procedure"], picked["clinical_note"]
        kcolor = "#0F8A5F" if picked["_kind"] == "Complete" else "#B7791F"
        st.markdown(
            f'<div class="casecard"><div class="row"><span class="kpill" style="background:{kcolor};">{picked["_kind"]}</span>'
            f'&nbsp; <b>{payer}</b></div><div class="note">{note}</div></div>',
            unsafe_allow_html=True,
        )
    else:
        case_id = st.text_input("Case ID", "CASE-CUSTOM")
        payer = st.text_input("Payer", "Premera Blue Cross")
        procedure = st.text_input("Procedure", "Lumbar Spine MRI")
        note = st.text_area("Clinical note", height=180)
    save = st.checkbox("Save result to MongoDB", value=True)
    run = st.button("Run Navigator", type="primary", use_container_width=True)

if run:
    if not note.strip():
        st.warning("Please provide a clinical note first.")
    else:
        sslot, cslot = st.empty(), st.empty()
        try:
            st.session_state["result"] = stream_run(case_id, payer, procedure, note, save, sslot, cslot)
        except Exception as exc:
            sslot.empty(); cslot.empty()
            st.session_state.pop("result", None)
            st.error("Run failed.")
            st.code(str(exc))

result = st.session_state.get("result")
if result:
    render_results(result)
elif not run:
    st.markdown(stepper_html(active=None, done=0), unsafe_allow_html=True)
    st.markdown('<div class="empty fade">Pick a case in the sidebar and press '
                '<b>Run Navigator</b> — you\'ll watch each agent work in real time.</div>',
                unsafe_allow_html=True)