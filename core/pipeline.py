"""Orchestration for the Navigator pipeline.

    raw note --> clinical_agent --> policy_agent --> decision_agent

Smoke test (no DB writes) from the project root:
    python -m core.pipeline
"""

from dotenv import load_dotenv
load_dotenv()

import asyncio
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache

from google.adk.agents import SequentialAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pymongo import MongoClient

from agents.clinical_agent import clinical_agent
from agents.policy_agent import policy_agent
from agents.decision_agent import decision_agent
from core.schemas import CaseAssessment, ClinicalExtraction, PolicyRequirements

APP_NAME = "priorauth_navigator"

navigator = SequentialAgent(
    name="navigator",
    sub_agents=[clinical_agent, policy_agent, decision_agent],
)


# --- helpers ----------------------------------------------------------------

@lru_cache(maxsize=1)
def _db():
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not set. Add it to your .env file.")
    return MongoClient(uri)[os.environ.get("MONGODB_DB", "priorauth")]


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text)
    return text.strip()


def _as_dict(value):
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, str):
        return json.loads(_strip_fences(value))
    raise ValueError(f"Unexpected state value type: {type(value)}")


def _enforce_decision_gate(a: CaseAssessment) -> CaseAssessment:
    """Safety net: never 'ready_to_submit' when a required criterion is
    not_met or unclear — even if the model said otherwise."""
    blocking = [
        e for e in a.gap_analysis.evaluations
        if e.is_required and e.verdict in ("not_met", "unclear")
    ]
    if blocking and a.decision_report.recommendation == "ready_to_submit":
        a.decision_report.recommendation = "submit_with_caveats"
        a.decision_report.rationale = (
            "[auto-adjusted] A required criterion is unmet or unclear. "
            + a.decision_report.rationale
        )
    return a


# --- core run ---------------------------------------------------------------

async def _run(case_id, payer, procedure, note, progress=None):
    session_service = InMemorySessionService()
    user_id, session_id = "demo_user", f"sess-{uuid.uuid4().hex[:8]}"
    await session_service.create_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    runner = Runner(
        agent=navigator, app_name=APP_NAME, session_service=session_service
    )

    prompt = (
        f"Case ID: {case_id}\n"
        f"Payer: {payer}\n"
        f"Requested procedure: {procedure}\n\n"
        f"Clinical note:\n{note}"
    )
    message = types.Content(role="user", parts=[types.Part(text=prompt)])

    agents_ran, start = [], time.time()
    async for event in runner.run_async(
        user_id=user_id, session_id=session_id, new_message=message
    ):
        if event.author and event.author not in agents_ran:
            agents_ran.append(event.author)
            if progress:
                progress(event.author)  # report each new agent as it starts
    total_ms = int((time.time() - start) * 1000)

    session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )

    for tool in policy_agent.tools:
        closer = getattr(tool, "close", None)
        if closer:
            try:
                await closer()
            except Exception:
                pass

    return session.state, agents_ran, total_ms


def run_case(case_id, payer, procedure, note, persist=True, progress=None):
    """Run one case end-to-end. `progress(agent_name)` fires as each agent starts."""
    state, agents_ran, total_ms = asyncio.run(
        _run(case_id, payer, procedure, note, progress=progress)
    )

    for key in ("clinical", "policy", "assessment"):
        if key not in state:
            raise RuntimeError(
                f"Agent did not produce '{key}'. Agents that ran: {agents_ran}"
            )

    clinical = ClinicalExtraction.model_validate(_as_dict(state["clinical"]))
    policy = PolicyRequirements.model_validate(_as_dict(state["policy"]))
    assessment = _enforce_decision_gate(
        CaseAssessment.model_validate(_as_dict(state["assessment"]))
    )

    if persist:
        _persist(case_id, payer, procedure, note,
                 clinical, policy, assessment, agents_ran, total_ms)

    return {
        "case_id": case_id,
        "clinical_extraction": clinical.model_dump(),
        "policy_requirements": policy.model_dump(),
        "gap_analysis": assessment.gap_analysis.model_dump(),
        "authorization_packet": assessment.authorization_packet.model_dump(),
        "decision_report": assessment.decision_report.model_dump(),
        "agents_ran": agents_ran,
        "total_latency_ms": total_ms,
    }


def _persist(case_id, payer, procedure, note,
             clinical, policy, assessment, agents_ran, total_ms):
    db = _db()
    now = datetime.now(timezone.utc)
    run_id = f"run-{now.strftime('%Y%m%dT%H%M%S')}"

    db.cases.update_one(
        {"_id": case_id},
        {"$set": {
            "payer": payer,
            "requested_procedure": {"name": procedure},
            "raw_note": note,
            "clinical_extraction": clinical.model_dump(),
            "status": "analyzed",
            "is_synthetic": True,
            "updated_at": now,
        }},
        upsert=True,
    )
    db.workflows.insert_one({
        "case_id": case_id, "run_id": run_id,
        "agents_ran": agents_ran, "total_latency_ms": total_ms,
        "completed_at": now,
    })
    db.results.insert_one({
        "case_id": case_id, "run_id": run_id,
        "policy_requirements": policy.model_dump(),
        "gap_analysis": assessment.gap_analysis.model_dump(),
        "authorization_packet": assessment.authorization_packet.model_dump(),
        "decision_report": assessment.decision_report.model_dump(),
        "created_at": now,
    })
    return run_id


if __name__ == "__main__":
    with open("data/clinical_notes.json", encoding="utf-8") as f:
        case = json.load(f)[0]
    out = run_case(
        case["case_id"], case["payer"], case["procedure"],
        case["clinical_note"], persist=False,
    )
    print(f"\nAgents ran: {out['agents_ran']}  ({out['total_latency_ms']} ms)\n")
    print(json.dumps(out["decision_report"], indent=2, ensure_ascii=False))