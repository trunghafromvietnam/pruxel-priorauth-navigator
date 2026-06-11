"""Pruxel PriorAuth Navigator — case workspace UI.

Run from the project root:
    streamlit run frontend/streamlit_app.py

Layout: header (case + status) | main case file (tabs) | right rail (AI workflow,
next best actions). While the pipeline runs, the right-rail agent cards update
live from the subprocess progress stream.
"""

import base64
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

LOGO = ROOT / "frontend" / "assets" / "logo.png"

RESULT_START = "===PRUXEL_RESULT_START==="
RESULT_END = "===PRUXEL_RESULT_END==="

AGENTS = [
    ("clinical_agent", "Clinical Agent", "Extracts structured facts from the provider note",
     '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>'),
    ("policy_agent", "Policy Agent", "Retrieves the payer policy via MongoDB MCP",
     '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/><path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3"/></svg>'),
    ("decision_agent", "Decision Agent", "Evaluates criteria and drafts the packet",
     '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/><path d="m9 14 2 2 4-4"/></svg>'),
]
AGENT_INDEX = {key: i for i, (key, _, _, _) in enumerate(AGENTS)}
LIVE_NOTES = {
    0: "Reading the clinical note…",
    1: "Querying MongoDB Atlas through the MCP server…",
    2: "Comparing facts against policy criteria…",
}

STATUS = {
    "ready_to_submit": ("#16A34A", "#EAF7EF", "Ready to Submit"),
    "submit_with_caveats": ("#D97706", "#FCF4E5", "Submit with Caveats"),
    "not_ready": ("#DC2626", "#FCEDEB", "Not Ready"),
}
VERDICT = {"met": ("#16A34A", "Met"), "not_met": ("#DC2626", "Not Met"), "unclear": ("#D97706", "Unclear")}
PRIORITY = {"high": "#DC2626", "medium": "#D97706", "low": "#64748B"}
CATEGORY_LABEL = {
    "symptom": "Symptom", "prior_treatment": "Prior treatment", "imaging": "Imaging",
    "measurement": "Measurement", "duration": "Duration", "comorbidity": "Comorbidity", "other": "Other",
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

#MainMenu, footer {visibility:hidden;}
header[data-testid="stHeader"] {background:transparent;}
.block-container {padding-top:3.4rem; max-width:1240px;}
.stApp {background:#F6F7FB;}
html, body, [class*="css"], .stApp, p, div, span, label {font-family:'Inter',sans-serif; color:#1E293B;}
h1,h2,h3,h4 {font-family:'Inter',sans-serif !important; color:#0F172A;}
section[data-testid="stSidebar"] {background:#FFFFFF; border-right:1px solid #E8EAF1;}
section[data-testid="stSidebar"] .block-container {padding-top:2.2rem;}
section[data-testid="stSidebar"] h3 {font-size:1.02rem; font-weight:800; color:#0F172A;}
section[data-testid="stSidebar"] label, section[data-testid="stSidebar"] p {color:#475569; font-size:.88rem;}
.stButton button[kind="primary"] {background:#4F46E5 !important; color:#FFFFFF !important;
  border:none !important; font-weight:700; border-radius:10px; padding:.55rem 1rem;}
.stButton button[kind="primary"] p {color:#FFFFFF !important;}
.stButton button[kind="primary"]:hover {background:#4338CA !important; color:#FFFFFF !important;}
.stTabs [data-baseweb="tab-list"] {gap:26px; border-bottom:1px solid #E8EAF1; margin-bottom:16px;}
.stTabs [data-baseweb="tab"] {font-weight:600; color:#64748B; padding:10px 2px; font-size:.94rem;}
.stTabs [aria-selected="true"] {color:#4F46E5;}
.stTabs [data-baseweb="tab-highlight"] {background-color:#4F46E5;}

.topbar {display:flex; align-items:center; gap:14px; margin-bottom:10px;}
.brandmark {width:38px; height:38px; border-radius:10px; background:linear-gradient(135deg,#6366F1,#4F46E5);
  display:flex; align-items:center; justify-content:center; color:#fff; font-weight:800; font-size:1.05rem;}
.brandname {font-weight:800; font-size:1.12rem; color:#0F172A; line-height:1.1;}
.brandsub {font-size:.78rem; color:#64748B; font-weight:500;}
.pill {display:inline-block; padding:4px 12px; border-radius:999px; font-size:.78rem; font-weight:700;}
.pill.case {background:#EEF0FE; color:#4F46E5;}
.pill.synth {background:#FFF7E8; color:#92600A; border:1px dashed #E8CD96;}
.pill.status {display:inline-flex; align-items:center; gap:6px;}
.spacer {flex:1;}

.card {background:#fff; border:1px solid #E8EAF1; border-radius:14px; padding:18px 20px; margin-bottom:14px;}
.cardtitle {display:flex; align-items:center; gap:9px; font-weight:700; color:#0F172A; margin-bottom:10px; font-size:.98rem;}
.cardtitle svg {width:17px; height:17px; color:#4F46E5;}

.casehead {font-size:1.55rem; font-weight:800; color:#0F172A; margin:2px 0 4px;}
.meta {color:#64748B; font-size:.88rem; font-weight:500; margin-bottom:6px;}
.meta b {color:#334155;}

.kv {margin-bottom:11px;}
.kv .k {font-size:.74rem; font-weight:700; color:#94A3B8; text-transform:uppercase; letter-spacing:.05em;}
.kv .v {font-size:.93rem; color:#1E293B; font-weight:500; margin-top:2px; line-height:1.45;}

.vstack3 {display:flex; gap:12px;}
.mini {flex:1; border-radius:12px; padding:13px 10px; text-align:center;}
.mini .n {font-size:1.45rem; font-weight:800;}
.mini .l {font-size:.76rem; font-weight:700; margin-top:1px;}

.donutwrap {text-align:center; padding:4px 0 2px;}
.donutlbl {font-weight:700; color:#0F172A; margin-top:6px;}
.donutsub {color:#64748B; font-size:.86rem; margin-top:3px; line-height:1.45;}

/* right rail agent cards */
.acard {background:#fff; border:1px solid #E8EAF1; border-radius:14px; padding:14px 16px; margin-bottom:11px;
  display:flex; gap:12px; align-items:flex-start; position:relative; transition:all .35s ease;}
.acard .aicon {width:38px; height:38px; border-radius:10px; flex:0 0 38px; display:flex; align-items:center;
  justify-content:center; background:#EEF0FE; color:#4F46E5;}
.acard .aicon svg {width:19px; height:19px;}
.acard .atitle {font-weight:700; color:#0F172A; font-size:.92rem;}
.acard .adesc {color:#64748B; font-size:.8rem; line-height:1.4; margin-top:2px;}
.acard .astate {position:absolute; top:12px; right:12px; width:20px; height:20px; border-radius:50%;
  display:flex; align-items:center; justify-content:center; font-size:.7rem; font-weight:800;}
.acard.pending {opacity:.55;}
.acard.pending .astate {border:2px solid #CBD5E1;}
.acard.active {border-color:#A5B4FC; box-shadow:0 0 0 4px rgba(99,102,241,.08);}
.acard.active .aicon {background:#4F46E5; color:#fff;}
.acard.active .astate {border:3px solid #E0E7FF; border-top-color:#4F46E5; animation:spin .8s linear infinite;}
.acard.done .astate {background:#16A34A; color:#fff;}
.alive {color:#4F46E5; font-size:.78rem; font-weight:600; margin-top:5px;}
@keyframes spin {to {transform:rotate(360deg);}}
.fade {animation:fadeUp .45s ease both;}
@keyframes fadeUp {from {opacity:0; transform:translateY(7px);} to {opacity:1; transform:none;}}

.timeline {display:flex; align-items:flex-start; justify-content:space-between; margin-top:6px;}
.tstep {display:flex; flex-direction:column; align-items:center; text-align:center; flex:1;}
.tdot {width:30px; height:30px; border-radius:50%; background:#EAF7EF; color:#16A34A; border:2px solid #16A34A;
  display:flex; align-items:center; justify-content:center; font-size:.78rem; font-weight:800;}
.tlbl {font-size:.78rem; font-weight:700; color:#0F172A; margin-top:7px;}
.ttime {font-size:.74rem; color:#94A3B8; margin-top:1px;}
.tline {flex:1; height:2px; background:#D7DCE7; margin-top:14px;}

.crit {background:#fff; border:1px solid #E8EAF1; border-radius:12px; padding:14px 16px; margin-bottom:10px;}
.crit .head {display:flex; align-items:flex-start; gap:8px;}
.crit .name {font-weight:600; color:#0F172A; font-size:.93rem; flex:1; line-height:1.45;}
.tag {display:inline-block; padding:2px 10px; border-radius:999px; font-size:.72rem; font-weight:700;}
.tag.req {background:#EEF0FE; color:#4F46E5;}
.tag.opt {background:#F1F5F9; color:#64748B;}
.vpill {display:inline-block; padding:3px 11px; border-radius:999px; font-size:.74rem; font-weight:700; color:#fff;}
.sub {color:#64748B; font-size:.85rem; line-height:1.5; margin-top:7px;}
.sub b {color:#334155;}
.excerpt {background:#F8FAFC; border-left:3px solid #C7D2FE; padding:8px 12px; border-radius:0 8px 8px 0;
  color:#475569; font-size:.83rem; margin-top:8px; font-style:italic;}

.factrow {display:flex; gap:10px; align-items:flex-start; padding:10px 0; border-bottom:1px solid #F1F5F9;}
.factrow:last-child {border-bottom:none;}
.fchip {flex:0 0 116px; text-align:center; padding:3px 8px; border-radius:8px; background:#EEF0FE; color:#4F46E5;
  font-size:.72rem; font-weight:700; margin-top:2px;}
.fchip.absent {background:#F1F5F9; color:#94A3B8;}
.fbody {flex:1;}
.fname {font-weight:600; color:#0F172A; font-size:.9rem;}
.fmeta {color:#64748B; font-size:.8rem; margin-top:2px; line-height:1.45;}
.fsrc {color:#94A3B8; font-size:.78rem; font-style:italic; margin-top:2px;}

.nba {display:flex; gap:10px; align-items:flex-start; background:#fff; border:1px solid #E8EAF1;
  border-radius:12px; padding:12px 14px; margin-bottom:9px;}
.nba .ndot {width:9px; height:9px; border-radius:50%; margin-top:6px; flex:0 0 9px;}
.nba .ntxt {flex:1; font-size:.86rem; color:#1E293B; line-height:1.45; font-weight:500;}
.nba .nflag {font-size:.7rem; font-weight:800; padding:2px 9px; border-radius:999px;}

.letter {background:#fff; border:1px solid #E8EAF1; border-radius:14px; padding:26px 30px; font-size:.95rem;
  line-height:1.75; color:#1E293B; white-space:pre-wrap;}
.banner {border-radius:14px; padding:18px 22px; margin-bottom:14px;}
.banner .bl {font-size:1.25rem; font-weight:800;}
.banner .br {font-size:.92rem; margin-top:6px; color:#334155; line-height:1.55;}
.emptybox {background:#fff; border:1px dashed #CBD5E1; border-radius:14px; padding:34px 26px; text-align:center;
  color:#64748B; font-size:.95rem;}
</style>
"""

ICONS = {
    "summary": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
    "gauge": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a10 10 0 1 0 10 10"/><path d="m12 12 5-5"/></svg>',
    "spark": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3z"/></svg>',
    "clock": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    "actions": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-9-9"/><path d="m16 5 3 3-7 7h-3v-3z"/></svg>',
}


@st.cache_data
def load_samples():
    cases = []
    for name, kind in (("clinical_notes.json", "Complete"), ("bad_cases.json", "Incomplete")):
        path = ROOT / "data" / name
        if path.exists():
            for c in json.loads(path.read_text(encoding="utf-8")):
                cases.append({**c, "_kind": kind})
    return cases


def agent_rail_html(active=None, done=0, times=None):
    parts = []
    for i, (_, title, desc, icon) in enumerate(AGENTS):
        state = "done" if i < done else ("active" if i == active else "pending")
        badge = "&#10003;" if state == "done" else ""
        live = f'<div class="alive">{LIVE_NOTES[i]}</div>' if state == "active" else ""
        stamp = ""
        if times and i in times and state == "done":
            stamp = f'<div class="alive" style="color:#16A34A;">Completed {times[i]}</div>'
        parts.append(
            f'<div class="acard {state}"><div class="aicon">{icon}</div>'
            f'<div><div class="atitle">{title}</div><div class="adesc">{desc}</div>{live}{stamp}</div>'
            f'<div class="astate">{badge}</div></div>'
        )
    return "".join(parts)


def donut_html(score):
    pct = round(score * 100)
    color = "#16A34A" if score >= 0.8 else ("#D97706" if score >= 0.5 else "#DC2626")
    r, c = 52, 2 * 3.14159 * 52
    filled = c * score
    return (
        f'<div class="donutwrap"><svg width="150" height="150" viewBox="0 0 130 130">'
        f'<circle cx="65" cy="65" r="{r}" fill="none" stroke="#EDF0F6" stroke-width="13"/>'
        f'<circle cx="65" cy="65" r="{r}" fill="none" stroke="{color}" stroke-width="13" stroke-linecap="round" '
        f'stroke-dasharray="{filled} {c}" transform="rotate(-90 65 65)"/>'
        f'<text x="65" y="62" text-anchor="middle" font-size="26" font-weight="800" fill="#0F172A" font-family="Inter">{pct}%</text>'
        f'<text x="65" y="82" text-anchor="middle" font-size="12" font-weight="600" fill="#64748B" font-family="Inter">Readiness</text>'
        f'</svg></div>'
    )


def stream_run(case_id, payer, procedure, note, persist, rail, mainslot):
    payload = json.dumps({"case_id": case_id, "payer": payer, "procedure": procedure,
                          "note": note, "persist": persist})
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "core.run_case_cli"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, cwd=str(ROOT), env=env,
    )
    proc.stdin.write(payload)
    proc.stdin.close()

    times = {}
    rail.markdown(agent_rail_html(active=0, done=0), unsafe_allow_html=True)
    mainslot.markdown(
        '<div class="emptybox fade">The Navigator is analyzing this case — '
        'watch each agent work in the panel on the right.</div>', unsafe_allow_html=True)

    buf = []
    for line in proc.stdout:
        if line.startswith("PRUXEL_PROGRESS:"):
            idx = AGENT_INDEX.get(line.split(":", 1)[1].strip())
            if idx is not None:
                for j in range(idx):
                    times.setdefault(j, datetime.now().strftime("%H:%M:%S"))
                rail.markdown(agent_rail_html(active=idx, done=idx, times=times), unsafe_allow_html=True)
        else:
            buf.append(line)
    proc.wait()

    out = "".join(buf)
    if RESULT_START in out and RESULT_END in out:
        for j in range(len(AGENTS)):
            times.setdefault(j, datetime.now().strftime("%H:%M:%S"))
        rail.markdown(agent_rail_html(active=None, done=3, times=times), unsafe_allow_html=True)
        result = json.loads(out.split(RESULT_START)[1].split(RESULT_END)[0].strip())
        result["_agent_times"] = times
        return result
    # Show only the real error; drop benign Windows asyncio teardown noise.
    err = out.split("Exception ignored")[0].strip() or out.strip()
    raise RuntimeError(err[-1800:] or "No output from pipeline")


def first_fact(facts, category):
    for f in facts:
        if f["category"] == category and f.get("present"):
            return f
    return None


def render_case_summary(result):
    clinical = result["clinical_extraction"]
    gaps = result["gap_analysis"]
    facts = clinical["clinical_facts"]
    met = sum(1 for e in gaps["evaluations"] if e["verdict"] == "met")
    unclear = sum(1 for e in gaps["evaluations"] if e["verdict"] == "unclear")
    notmet = sum(1 for e in gaps["evaluations"] if e["verdict"] == "not_met")

    c1, c2 = st.columns([1.25, 1])
    with c1:
        dx = clinical["diagnoses"][0]["description"] if clinical["diagnoses"] else "Not documented"
        dur = first_fact(facts, "duration")
        sym = [f["fact"] for f in facts if f["category"] == "symptom" and f.get("present")]
        tx = [f"{f['fact']}" + (f" ({f['date_or_duration']})" if f.get("date_or_duration") else "")
              for f in facts if f["category"] == "prior_treatment" and f.get("present")]
        img = [f["fact"] for f in facts if f["category"] == "imaging" and f.get("present")]
        rows = [("Primary condition", dx),
                ("Duration", (dur.get("value") or dur.get("date_or_duration")) if dur else "Not documented"),
                ("Symptoms", ", ".join(sym) if sym else "Not documented"),
                ("Previous treatments", "; ".join(tx) if tx else "Not documented"),
                ("Imaging", ", ".join(img) if img else "Not documented")]
        kv = "".join(f'<div class="kv"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in rows)
        conf = clinical.get("extraction_confidence", 0)
        st.markdown(
            f'<div class="card fade"><div class="cardtitle">{ICONS["summary"]} Clinical Summary</div>'
            f'{kv}<div class="kv"><div class="k">Extraction confidence</div>'
            f'<div class="v">{conf * 100:.0f}% · {len(facts)} facts extracted</div></div></div>',
            unsafe_allow_html=True)
    with c2:
        likely = result["decision_report"]["approval_likelihood"].title()
        st.markdown(
            f'<div class="card fade"><div class="cardtitle">{ICONS["gauge"]} Authorization Readiness</div>'
            f'{donut_html(gaps["readiness_score"])}'
            f'<div class="donutlbl" style="text-align:center;">{likely} likelihood of approval</div>'
            f'<div class="donutsub" style="text-align:center;">{gaps["required_unmet_count"]} required gap(s) remaining</div>'
            f'<div class="vstack3" style="margin-top:14px;">'
            f'<div class="mini" style="background:#EAF7EF;"><div class="n" style="color:#16A34A;">{met}</div><div class="l" style="color:#16A34A;">Met</div></div>'
            f'<div class="mini" style="background:#FCF4E5;"><div class="n" style="color:#D97706;">{unclear}</div><div class="l" style="color:#D97706;">Unclear</div></div>'
            f'<div class="mini" style="background:#FCEDEB;"><div class="n" style="color:#DC2626;">{notmet}</div><div class="l" style="color:#DC2626;">Not Met</div></div>'
            f'</div></div>', unsafe_allow_html=True)

    times = result.get("_agent_times", {})
    steps = [("Case created", times.get(0, "")), ("Clinical analysis", times.get(0, "")),
             ("Policy retrieval", times.get(1, "")), ("Gap analysis", times.get(2, "")),
             ("Packet generated", times.get(2, ""))]
    tl = []
    for i, (lbl, t) in enumerate(steps):
        tl.append(f'<div class="tstep"><div class="tdot">&#10003;</div><div class="tlbl">{lbl}</div><div class="ttime">{t}</div></div>')
        if i < len(steps) - 1:
            tl.append('<div class="tline"></div>')
    st.markdown(
        f'<div class="card fade"><div class="cardtitle">{ICONS["clock"]} Case Timeline</div>'
        f'<div class="timeline">{"".join(tl)}</div></div>', unsafe_allow_html=True)

    if result.get("_note"):
        with st.expander("Provider note (source document)"):
            st.text(result["_note"])


def render_results(result, main, rail):
    decision = result["decision_report"]
    gaps = result["gap_analysis"]
    packet = result["authorization_packet"]
    criteria = {c["criterion_id"]: c for c in result["policy_requirements"]["criteria"]}

    with main:
        color, bg, label = STATUS.get(decision["recommendation"], ("#64748B", "#F1F5F9", "Unknown"))
        st.markdown(
            f'<div class="banner fade" style="background:{bg}; border-left:5px solid {color};">'
            f'<div class="bl" style="color:{color};">{label}</div>'
            f'<div class="br">{decision["rationale"]}</div></div>', unsafe_allow_html=True)

        t1, t2, t3, t4, t5 = st.tabs(["Case Summary", "Clinical Facts", "Policy Requirements",
                                      "Gap Analysis", "Authorization Packet"])
        with t1:
            render_case_summary(result)
        with t2:
            rows = ""
            for f in result["clinical_extraction"]["clinical_facts"]:
                chip = CATEGORY_LABEL.get(f["category"], f["category"])
                cls = "" if f.get("present") else " absent"
                val = f.get("value") or ""
                dt = f.get("date_or_duration") or ""
                meta = " · ".join(x for x in (val, dt) if x)
                src = f'<div class="fsrc">"{f["source_span"]}"</div>' if f.get("source_span") else ""
                conf = f.get("confidence")
                conftxt = f' · confidence {conf * 100:.0f}%' if conf is not None else ""
                presence = "" if f.get("present") else " (absent)"
                rows += (f'<div class="factrow"><div class="fchip{cls}">{chip}</div>'
                         f'<div class="fbody"><div class="fname">{f["fact"]}{presence}</div>'
                         f'<div class="fmeta">{meta}{conftxt}</div>{src}</div></div>')
            st.markdown(f'<div class="card fade">{rows}</div>', unsafe_allow_html=True)
        with t3:
            pol = result["policy_requirements"]
            head = (f'<div class="meta" style="margin-bottom:10px;">'
                    f'<b>{pol.get("policy_id") or "Policy"}</b> · {pol["payer"]} · {pol["procedure"]}</div>')
            rows = ""
            for c in pol["criteria"]:
                req = '<span class="tag req">Required</span>' if c["requirement_type"] == "required" else f'<span class="tag opt">{c["requirement_type"].title()}</span>'
                ex = f'<div class="excerpt">&ldquo;{c["policy_excerpt"]}&rdquo;</div>' if c.get("policy_excerpt") else ""
                ev = f'<div class="sub"><b>Expected evidence:</b> {c["expected_evidence"]}</div>' if c.get("expected_evidence") else ""
                rows += (f'<div class="crit"><div class="head"><div class="name">{c["criterion_id"]} — {c["description"]}</div>{req}</div>'
                         f'{ex}{ev}</div>')
            st.markdown(f'<div class="fade">{head}{rows}</div>', unsafe_allow_html=True)
        with t4:
            rows = ""
            for e in gaps["evaluations"]:
                vc, vl = VERDICT.get(e["verdict"], ("#64748B", e["verdict"]))
                desc = criteria.get(e["criterion_id"], {}).get("description", e["criterion_id"])
                req = '<span class="tag req">Required</span>' if e["is_required"] else '<span class="tag opt">Optional</span>'
                ev = f'<div class="sub"><b>Evidence:</b> {e["supporting_fact"]}</div>' if e.get("supporting_fact") else ""
                rows += (f'<div class="crit"><div class="head"><div class="name">{desc}</div>{req}'
                         f'<span class="vpill" style="background:{vc};">{vl}</span></div>'
                         f'{ev}<div class="sub">{e["rationale"]}</div></div>')
            st.markdown(f'<div class="fade">{rows}</div>', unsafe_allow_html=True)
        with t5:
            st.caption("Review and edit the drafted letter before downloading — the assistant "
                       "prepares it, a human approves it.")
            edited = st.text_area("Authorization letter", packet["letter_body"], height=340,
                                  label_visibility="collapsed")
            st.download_button("Download letter (.txt)", edited,
                               file_name=f'{result["case_id"]}_authorization_letter.txt',
                               use_container_width=True)
            if packet.get("justifications"):
                rows = "".join(
                    f'<div class="crit"><div class="name" style="font-weight:500;">{j["statement"]}'
                    + (f'<div class="sub"><b>Evidence:</b> {j["evidence_ref"]}</div>' if j.get("evidence_ref") else "")
                    + '</div></div>'
                    for j in packet["justifications"])
                st.markdown(f'<div class="cardtitle" style="margin-top:14px;">Justifications</div>{rows}',
                            unsafe_allow_html=True)

    with rail:
        items = ""
        for o in packet.get("outstanding_items", []):
            col = PRIORITY.get(o["priority"], "#64748B")
            items += (f'<div class="nba"><div class="ndot" style="background:{col};"></div>'
                      f'<div class="ntxt">{o["needed"]}</div>'
                      f'<div class="nflag" style="background:{col}1A; color:{col};">{o["priority"].upper()}</div></div>')
        if not items:
            items = ('<div class="nba"><div class="ndot" style="background:#16A34A;"></div>'
                     '<div class="ntxt">All required criteria are met. The packet is ready for human review.</div></div>')
        st.markdown(f'<div class="cardtitle" style="margin-top:16px;">{ICONS["actions"]} Next Best Actions</div>{items}',
                    unsafe_allow_html=True)
        st.caption(f'Policy retrieved from MongoDB Atlas via the MongoDB MCP server · '
                   f'{result["total_latency_ms"] / 1000:.1f}s total')


# --- app ----------------------------------------------------------------------

_page_icon = "\U0001FA7A"
if LOGO.exists():
    try:
        from PIL import Image
        _page_icon = Image.open(LOGO)
    except Exception:
        pass

st.set_page_config(page_title="Pruxel PriorAuth Navigator", page_icon=_page_icon,
                   layout="wide", initial_sidebar_state="expanded")
st.markdown(CSS, unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### New case")
    samples = load_samples()
    mode = st.radio("Input", ["Sample case", "Custom"], horizontal=True)
    if mode == "Sample case" and samples:
        options = {f'{c["case_id"]} · {c["procedure"]}': c for c in samples}
        picked = options[st.selectbox("Choose a case", list(options))]
        case_id, payer = picked["case_id"], picked["payer"]
        procedure, note = picked["procedure"], picked["clinical_note"]
        kc = "#16A34A" if picked["_kind"] == "Complete" else "#D97706"
        st.markdown(f'<span class="pill" style="background:{kc}1A; color:{kc};">{picked["_kind"]} documentation</span>',
                    unsafe_allow_html=True)
        st.text_area("Clinical note", note, height=170, disabled=True)
    else:
        case_id = st.text_input("Case ID", "CASE-CUSTOM")
        payer = st.text_input("Payer", "Premera Blue Cross")
        procedure = st.text_input("Procedure", "Lumbar Spine MRI")
        note = st.text_area("Clinical note", height=170)
    save = st.checkbox("Save result to MongoDB", value=True)
    run = st.button("Run Navigator", type="primary", use_container_width=True)

result = st.session_state.get("result")
queued = st.session_state.pop("queued", None)
has_result = result is not None and queued is None

status_pill = ""
if has_result:
    c, bg, lbl = STATUS.get(result["decision_report"]["recommendation"], ("#64748B", "#F1F5F9", ""))
    status_pill = f'<span class="pill status" style="background:{bg}; color:{c};">&#10003; Analysis complete</span>'

if LOGO.exists():
    _b64 = base64.b64encode(LOGO.read_bytes()).decode()
    brandmark = (f'<img src="data:image/png;base64,{_b64}" '
                 f'style="width:40px;height:40px;border-radius:10px;object-fit:contain;"/>')
else:
    brandmark = '<div class="brandmark">P</div>'

st.markdown(
    f'<div class="topbar">{brandmark}'
    f'<div><div class="brandname">Pruxel PriorAuth Navigator</div>'
    f'<div class="brandsub">Prior-authorization workspace</div></div>'
    f'<span class="pill case">Case: {case_id}</span>'
    f'<span class="pill synth">Synthetic data only — not for clinical use</span>'
    f'<div class="spacer"></div>{status_pill}</div>', unsafe_allow_html=True)

st.markdown(f'<div class="casehead">{procedure}</div>'
            f'<div class="meta">Payer: <b>{payer}</b> &nbsp;·&nbsp; Case ID: <b>{case_id}</b></div>',
            unsafe_allow_html=True)

col_main, col_rail = st.columns([2.45, 1.05], gap="medium")
with col_rail:
    st.markdown(f'<div class="cardtitle">{ICONS["spark"]} AI Workflow</div>', unsafe_allow_html=True)
    rail_slot = st.empty()
    rail_extra = st.container()
with col_main:
    main_slot = st.empty()
    main_body = st.container()

if run:
    if not note.strip():
        st.warning("Please provide a clinical note first.")
    else:
        # Queue the run and rerun once so the previous case's results are
        # cleared from the page before the long pipeline starts.
        st.session_state.pop("result", None)
        st.session_state["queued"] = {"case_id": case_id, "payer": payer,
                                      "procedure": procedure, "note": note, "save": save}
        st.rerun()

if queued:
    try:
        res = stream_run(queued["case_id"], queued["payer"], queued["procedure"],
                         queued["note"], queued["save"], rail_slot, main_slot)
        res["_note"] = queued["note"]
        st.session_state["result"] = res
        st.rerun()  # repaint cleanly with the Analysis complete pill
    except Exception as exc:
        main_slot.empty()
        with main_body:
            st.error("Run failed.")
            st.code(str(exc))
elif has_result:
    rail_slot.markdown(agent_rail_html(active=None, done=3, times=result.get("_agent_times")),
                       unsafe_allow_html=True)
    render_results(result, main_body, rail_extra)
else:
    rail_slot.markdown(agent_rail_html(active=None, done=0), unsafe_allow_html=True)
    main_slot.markdown('<div class="emptybox">Pick a case in the sidebar and press '
                       '<b>Run Navigator</b> — the workspace fills in as the agents work.</div>',
                       unsafe_allow_html=True)