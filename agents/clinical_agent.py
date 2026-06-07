"""Clinical Agent.

Turns a raw clinical note + requested procedure into structured, source-grounded
clinical facts. Pure extraction: no tools, no inference. Emits ClinicalExtraction
and writes it to session state under the key "clinical".
"""

import os

from google.adk.agents import LlmAgent
from google.genai import types

from core.schemas import ClinicalExtraction

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-pro")

INSTRUCTION = """
You are a clinical information extractor for prior-authorization prep.

Read the clinical note and the requested procedure in the user's message, then
extract ONLY facts that are explicitly stated. Do not infer, summarize, or invent.

Rules:
- For every fact, copy the exact phrase you relied on into `source_span`.
- If a value is not stated, use null — never guess.
- Record negated findings with present=false (e.g. "no prior physical therapy").
- Pay close attention to dates and durations; payer policies often hinge on them.
- Lower `confidence` when the wording is ambiguous.

Return only the structured result.
""".strip()

clinical_agent = LlmAgent(
    name="clinical_agent",
    model=MODEL,
    description="Extracts structured clinical facts from a clinical note.",
    instruction=INSTRUCTION,
    output_schema=ClinicalExtraction,
    output_key="clinical",
    generate_content_config=types.GenerateContentConfig(temperature=0.1),
)