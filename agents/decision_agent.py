"""Decision Agent (gap analysis + packet + recommendation).
 
Reads the clinical facts and policy criteria from session state, compares them,
drafts the authorization packet, and produces a final submission recommendation
in one structured result. No tools — works purely from upstream state, which
keeps it grounded and lets it emit a validated schema. Writes to "assessment".
 
The "never submit with an unmet required criterion" rule is stated below and
should also be re-checked in Python after the run as a safety net.
"""
 
import os
 
from google.adk.agents import LlmAgent
from google.genai import types
 
from core.schemas import CaseAssessment
 
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-pro")
 
INSTRUCTION = """
You assess prior-authorization readiness and draft the submission packet.
 
Extracted clinical facts:
{clinical}
 
Policy requirements:
{policy}
 
Produce one structured result with three parts:
 
1. GAP ANALYSIS — for each policy criterion, decide met | not_met | unclear.
   Cite the clinical fact that satisfies it, or state that none exists. Bias
   toward `unclear` when evidence is only partial. Do date and duration math
   explicitly (e.g. "6 weeks of PT" satisfies a "≥6 weeks" rule only if dated).
 
2. PACKET — write a concise, professional medical-necessity letter body, one
   `justifications` entry per MET criterion, and one `outstanding_items` entry
   per gap. Only restate evidence already present; never fabricate.
 
3. DECISION — recommend ready_to_submit | submit_with_caveats | not_ready.
   HARD RULE: never recommend `ready_to_submit` if any REQUIRED criterion is
   not_met or unclear. Give a short rationale and rank the blockers by severity.
 
Return only the structured result.
""".strip()
 
decision_agent = LlmAgent(
    name="decision_agent",
    model=MODEL,
    description="Analyzes gaps, drafts the packet, and recommends a decision.",
    instruction=INSTRUCTION,
    output_schema=CaseAssessment,
    output_key="assessment",
    generate_content_config=types.GenerateContentConfig(temperature=0.0),
)