"""Policy Agent.

Finds the governing medical-necessity policy via the MongoDB MCP server and
breaks it into discrete, checkable criteria. Writes its JSON output to session
state under the key "policy".

Note: an ADK agent cannot use both `output_schema` and tools at the same time,
so this agent uses the MongoDB toolset and is instructed to return JSON in the
PolicyRequirements shape. The orchestration layer validates it with
`PolicyRequirements.model_validate_json(...)` after the run.
"""

import os

from google.adk.agents import LlmAgent
from google.genai import types

from core.mcp_tools import mongodb_toolset

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-pro")

INSTRUCTION = """
You are a payer-policy analyst.

Extracted clinical facts for context:
{clinical}

Goal: find the governing medical-necessity policy for the requested payer and
procedure, then decompose it into atomic, checkable criteria.

Steps:
1. Use the MongoDB tools to query the `policies` collection in the `priorauth`
   database. Filter on the payer and the procedure's CPT code.
2. Read the matched policy text and break it into discrete criteria. For each:
   - criterion_id, description
   - requirement_type: "required" | "conditional" | "informational"
   - condition (for conditional criteria, else null)
   - policy_excerpt: the exact source phrase
   - expected_evidence: what documentation would satisfy it
3. Never invent a requirement. Every criterion must trace to the policy text.

Return ONLY a JSON object in this exact shape (no markdown, no prose):
{
  "policy_id": str, "payer": str, "plan": str|null, "procedure": str,
  "policy_version": str|null, "effective_date": str|null,
  "criteria": [
    {"criterion_id": str, "description": str,
     "requirement_type": "required"|"conditional"|"informational",
     "condition": str|null, "policy_excerpt": str|null,
     "expected_evidence": str|null}
  ]
}
""".strip()

policy_agent = LlmAgent(
    name="policy_agent",
    model=MODEL,
    description="Retrieves and normalizes the payer's medical-necessity policy.",
    instruction=INSTRUCTION,
    tools=[mongodb_toolset(read_only=True)],
    output_key="policy",
    generate_content_config=types.GenerateContentConfig(temperature=0.1),
)