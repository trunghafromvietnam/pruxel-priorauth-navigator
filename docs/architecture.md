# Pruxel PriorAuth Navigator — Architecture & Build Guide

**Track:** Google Cloud Rapid Agent Hackathon · MongoDB Track
**Builder:** Solo founder · ~10 days to deadline (June 11)
**Stack:** Streamlit · Python · MongoDB Atlas · Gemini 2.5 Pro · Google Agent Development Kit (ADK) · Google Cloud

> **Verified stack facts used in this document (as of June 2026):**
> - ADK Python 2.0 is GA (`pip install google-adk`, requires Python 3.11+). Core imports: `from google.adk.agents import Agent, LlmAgent, SequentialAgent`.
> - Gemini 2.5 Pro is available to ADK as `model="gemini-2.5-pro"`.
> - The **MongoDB MCP Server** (`npx -y mongodb-mcp-server`) is the official MongoDB partner MCP server. ADK consumes it via `McpToolset`. This is your "partner's MCP server" for the judging criteria — wire it in deliberately and show it on camera.
> - Two auth modes for Gemini in ADK: Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=TRUE` + project/location) or AI Studio key (`GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI=FALSE`). For a Google Cloud hackathon, **use Vertex AI** — judges score "interaction with Google Cloud."

---

## SECTION 1 — The Business Problem in Plain English

**What prior authorization is.** Before a clinic can order an expensive procedure — an MRI, a CT scan, a specialty drug infusion, a surgery — most insurance plans require the provider to first prove the procedure is medically necessary and matches the payer's policy. That proof is the "prior authorization" (PA) packet. If the packet is incomplete or doesn't cite the right policy criteria, the payer denies it, and the patient waits.

**Who suffers.**
- **Patients** wait days to weeks for care that's already been clinically decided. For oncology, cardiac, and imaging cases, that delay has real medical cost.
- **Clinic staff** (nurses, medical assistants, PA coordinators) spend hours per case reading clinical notes, hunting through payer policy PDFs, and assembling justification documents. It's repetitive, high-volume, and burnout-inducing.
- **Providers/clinics** eat the administrative cost. Surveys consistently put PA among the top administrative burdens in US healthcare, costing practices billions of hours annually and delaying or abandoning a meaningful share of treatments.

**Why it exists.** Payers use PA to control utilization and cost. Each payer publishes its own medical-necessity criteria, those criteria differ by plan and change over time, and the clinical evidence lives in unstructured notes. There is no shared structured format, so a human has to bridge "what the chart says" and "what this specific policy requires."

**Why it's important.** It sits directly on the critical path to care. Reducing prep time from ~30–60 minutes to a few minutes per case, while *increasing* first-pass approval rate, is simultaneously a clinical-outcome win, a labor-cost win, and a revenue-cycle win.

**Why AI is uniquely positioned.** PA prep is fundamentally a *language alignment* task: read unstructured clinical narrative, read unstructured policy text, and compute the intersection ("does the chart satisfy every required criterion, and if not, what's missing?"). This is exactly what an LLM with retrieval is good at — and it's a poor fit for rigid rules engines because both inputs are natural language that varies per payer and per clinician. An **agentic** approach fits because the work is naturally a pipeline of specialized steps (extract → retrieve policy → compare → assemble → score), each of which benefits from a focused model role plus tool access to the data layer. That's the case the project makes.

---

## SECTION 2 — Agent Architecture

**Orchestration model.** Five specialist `LlmAgent`s run as a `SequentialAgent` pipeline named **Navigator**, sharing one ADK session state. State keys flow downstream:

```
Navigator (SequentialAgent)
  1. ClinicalAgent      -> writes  state["clinical"]
  2. PolicyAgent        -> writes  state["policy"]   (uses MongoDB MCP + Vector Search)
  3. GapAnalysisAgent   -> writes  state["gaps"]
  4. PackageAgent       -> writes  state["packet"]
  5. DecisionAgent      -> writes  state["decision"]
```

Each agent's `output_schema` is a Pydantic model (Section 3), so every hop produces validated JSON, not free text. The MongoDB MCP server is attached as an `McpToolset` to the agents that touch the data layer (Policy, Package, Decision write-back). Gemini 2.5 Pro is the reasoning model for all five; you can downgrade ClinicalAgent to `gemini-2.5-flash` to save latency/cost if needed.

### 2.1 Clinical Agent
- **Purpose:** Turn a raw clinical note into structured clinical facts (diagnosis codes, symptoms, prior conservative treatments tried, durations, imaging history, relevant measurements).
- **Inputs:** Raw clinical note text + requested procedure (e.g., "lumbar spine MRI") + ICD/CPT hints if available.
- **Outputs:** `ClinicalExtraction` JSON (Section 3.1).
- **Prompt strategy:** Role = "clinical information extractor." Instruct it to extract *only what is stated*, attach a verbatim `source_span` for every fact, and emit `null` rather than guessing. Few-shot with one annotated note. Force JSON via `output_schema`. Temperature low (0.1).
- **Failure modes:** Hallucinated facts not in the note; conflating negated findings ("no prior PT") with positive ones; missing dates/durations that policies hinge on.
- **Mitigations:** Require `source_span` for each field (makes hallucinations visible and auditable); a negation check in the prompt; flag low-confidence fields.
- **Future improvements:** Swap to a medical NER model (e.g., MedSpaCy/Vertex healthcare NLP) for entity grounding; map free text to ICD-10/CPT via a code lookup tool; multi-document ingestion (labs, imaging reports, prior auth history).

### 2.2 Policy Agent
- **Purpose:** Given the payer + procedure, retrieve the governing medical-necessity policy and normalize its requirements into a checklist of atomic, checkable criteria.
- **Inputs:** Payer name/plan, procedure, and `state["clinical"]` (to scope retrieval). Tools: MongoDB MCP server (query `policies`) + Atlas Vector Search over policy chunks.
- **Outputs:** `PolicyRequirements` JSON (Section 3.2).
- **Prompt strategy:** Two-step. (a) Use MCP/vector search to fetch the most relevant policy chunks for this payer+procedure. (b) Instruct Gemini to decompose policy prose into a list of discrete `criteria`, each with an `id`, `description`, `requirement_type` (required/conditional), and the `policy_excerpt` it came from. Never invent criteria; cite the chunk.
- **Failure modes:** Wrong policy version retrieved; over-broad criteria that aren't truly required; missing conditional logic ("required unless X").
- **Mitigations:** Store `effective_date`/`version` on every policy and filter on it; keep retrieval `k` small with a metadata pre-filter on payer+procedure; require an excerpt per criterion.
- **Future improvements:** Payer policy ingestion pipeline (scrape/upload + chunk + embed nightly); policy-change diffing and alerts; per-plan overrides; structured criteria authored once and reused.

### 2.3 Gap Analysis Agent
- **Purpose:** Compare extracted clinical facts against each policy criterion and decide met / not-met / unclear, with rationale.
- **Inputs:** `state["clinical"]` + `state["policy"]`.
- **Outputs:** `GapAnalysis` JSON (Section 3.3).
- **Prompt strategy:** Deterministic comparison. For each criterion, instruct the model to cite the specific clinical fact that satisfies it (or state none exists). Output a per-criterion verdict + an overall `readiness_score`. Temperature 0. This is the analytical core — keep its reasoning explicit and grounded only in the two structured inputs (not the raw note), which constrains hallucination.
- **Failure modes:** Marking "unclear" as "met" (false confidence → denial risk); missing that a date requirement (e.g., "6 weeks of PT") isn't satisfied by a present-but-undated fact.
- **Mitigations:** Three-state verdict with a bias toward `unclear` when evidence is partial; explicit date/duration arithmetic step; show the rationale and the cited fact in the UI so a human verifies.
- **Future improvements:** Confidence calibration against historical approval/denial outcomes; learn payer-specific strictness; suggest the exact note addendum language that would close each gap.

### 2.4 Authorization Package Agent
- **Purpose:** Assemble the submission packet — cover summary, criterion-by-criterion justification mapping evidence to policy, list of attachments, and a prioritized list of missing items the clinic must obtain.
- **Inputs:** `state["clinical"]`, `state["policy"]`, `state["gaps"]`. Tool: MongoDB MCP (read patient/case metadata).
- **Outputs:** `AuthorizationPacket` JSON (Section 3.4), later rendered to a PDF/printable view.
- **Prompt strategy:** Templated generation. Produce a professional medical-necessity letter body plus a structured `justifications[]` array (one per met criterion) and `outstanding_items[]` (one per gap). Tone: clinical, payer-facing, no fabrication — only restate evidence already present.
- **Failure modes:** Padding the letter with unsupported claims; restating a gap as if satisfied; inconsistent CPT/ICD codes vs. the clinical extraction.
- **Mitigations:** Packet may only reference facts/criteria present in upstream state (enforced by passing only structured inputs); a final self-check instruction ("every justification must map to a `met` criterion").
- **Future improvements:** Payer-specific letter templates; auto-fill payer PA forms; e-signature + direct submission via payer portals/X12 278.

### 2.5 Decision Agent
- **Purpose:** Produce a single, explainable submission recommendation: **Ready to submit / Submit with caveats / Not ready**, with the top blockers and an estimated approval likelihood band.
- **Inputs:** `state["gaps"]`, `state["packet"]`. Tool: MongoDB MCP (write the final `results` document).
- **Outputs:** `DecisionReport` JSON (Section 3.5); persists the whole case result.
- **Prompt strategy:** Scoring + recommendation. Map readiness_score + count/severity of unmet-required criteria to a recommendation enum. Force a short, human-readable `rationale` and a ranked `blockers[]`. This agent must never say "submit" while any *required* criterion is `not_met`.
- **Failure modes:** Optimism bias; collapsing required vs. optional gaps; non-deterministic recommendations across runs.
- **Mitigations:** Encode the gate as an explicit rule in the prompt *and* validate in Python after the model returns (belt-and-suspenders); temperature 0.
- **Future improvements:** Train the likelihood band on real adjudication outcomes; feedback loop that updates policy criteria when denials reveal missed requirements; human-in-the-loop approval step before any auto-submission.

---

## SECTION 3 — Exact JSON Schemas

All schemas are JSON Schema (2020-12) and double as ADK `output_schema` Pydantic models. Each is followed by a valid example instance.

### 3.1 Clinical Note Extraction
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "ClinicalExtraction",
  "type": "object",
  "required": ["case_id", "requested_procedure", "diagnoses", "clinical_facts", "extraction_confidence"],
  "properties": {
    "case_id": { "type": "string" },
    "requested_procedure": {
      "type": "object",
      "required": ["name"],
      "properties": {
        "name": { "type": "string" },
        "cpt_code": { "type": ["string", "null"] },
        "body_site": { "type": ["string", "null"] }
      }
    },
    "diagnoses": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["description"],
        "properties": {
          "description": { "type": "string" },
          "icd10_code": { "type": ["string", "null"] },
          "source_span": { "type": ["string", "null"] }
        }
      }
    },
    "clinical_facts": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["fact", "category", "present"],
        "properties": {
          "fact": { "type": "string" },
          "category": { "type": "string", "enum": ["symptom", "prior_treatment", "imaging", "measurement", "duration", "comorbidity", "other"] },
          "present": { "type": "boolean" },
          "value": { "type": ["string", "null"] },
          "date_or_duration": { "type": ["string", "null"] },
          "source_span": { "type": ["string", "null"] },
          "confidence": { "type": "number", "minimum": 0, "maximum": 1 }
        }
      }
    },
    "extraction_confidence": { "type": "number", "minimum": 0, "maximum": 1 },
    "warnings": { "type": "array", "items": { "type": "string" } }
  }
}
```
**Example:**
```json
{
  "case_id": "CASE-1042",
  "requested_procedure": { "name": "Lumbar spine MRI without contrast", "cpt_code": "72148", "body_site": "lumbar spine" },
  "diagnoses": [
    { "description": "Chronic low back pain with radiculopathy", "icd10_code": "M54.16", "source_span": "chronic LBP radiating to left leg x4 months" }
  ],
  "clinical_facts": [
    { "fact": "Physical therapy completed", "category": "prior_treatment", "present": true, "value": "8 sessions", "date_or_duration": "6 weeks ending 2026-04-20", "source_span": "completed 6 weeks of PT", "confidence": 0.96 },
    { "fact": "NSAID trial", "category": "prior_treatment", "present": true, "value": "naproxen", "date_or_duration": "8 weeks", "source_span": "naproxen 500mg BID x8wks", "confidence": 0.9 },
    { "fact": "Red-flag neuro deficit", "category": "symptom", "present": false, "value": null, "date_or_duration": null, "source_span": "no bowel/bladder dysfunction", "confidence": 0.88 }
  ],
  "extraction_confidence": 0.92,
  "warnings": []
}
```

### 3.2 Policy Requirements
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "PolicyRequirements",
  "type": "object",
  "required": ["policy_id", "payer", "procedure", "criteria"],
  "properties": {
    "policy_id": { "type": "string" },
    "payer": { "type": "string" },
    "plan": { "type": ["string", "null"] },
    "procedure": { "type": "string" },
    "policy_version": { "type": ["string", "null"] },
    "effective_date": { "type": ["string", "null"], "format": "date" },
    "criteria": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["criterion_id", "description", "requirement_type"],
        "properties": {
          "criterion_id": { "type": "string" },
          "description": { "type": "string" },
          "requirement_type": { "type": "string", "enum": ["required", "conditional", "informational"] },
          "condition": { "type": ["string", "null"] },
          "policy_excerpt": { "type": ["string", "null"] },
          "expected_evidence": { "type": ["string", "null"] }
        }
      }
    },
    "retrieval_meta": {
      "type": "object",
      "properties": {
        "source_chunks": { "type": "array", "items": { "type": "string" } },
        "vector_score": { "type": ["number", "null"] }
      }
    }
  }
}
```
**Example:**
```json
{
  "policy_id": "POL-ACME-72148",
  "payer": "Acme Health",
  "plan": "PPO",
  "procedure": "Lumbar spine MRI without contrast",
  "policy_version": "2026.1",
  "effective_date": "2026-01-01",
  "criteria": [
    { "criterion_id": "C1", "description": "≥6 weeks of conservative therapy (PT and/or NSAIDs) attempted", "requirement_type": "required", "condition": null, "policy_excerpt": "documented 6 weeks of conservative management", "expected_evidence": "PT records or medication trial with dates" },
    { "criterion_id": "C2", "description": "Persistent symptoms after conservative therapy", "requirement_type": "required", "condition": null, "policy_excerpt": "symptoms persist despite therapy", "expected_evidence": "follow-up note" },
    { "criterion_id": "C3", "description": "Red-flag findings warrant expedited imaging", "requirement_type": "conditional", "condition": "if cauda equina or progressive deficit present, skip C1", "policy_excerpt": "expedited imaging for neurological emergency", "expected_evidence": "neuro exam" }
  ],
  "retrieval_meta": { "source_chunks": ["chunk_ACME_72148_03", "chunk_ACME_72148_05"], "vector_score": 0.81 }
}
```

### 3.3 Gap Analysis
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "GapAnalysis",
  "type": "object",
  "required": ["case_id", "policy_id", "evaluations", "readiness_score", "required_unmet_count"],
  "properties": {
    "case_id": { "type": "string" },
    "policy_id": { "type": "string" },
    "evaluations": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["criterion_id", "verdict"],
        "properties": {
          "criterion_id": { "type": "string" },
          "verdict": { "type": "string", "enum": ["met", "not_met", "unclear"] },
          "supporting_fact": { "type": ["string", "null"] },
          "rationale": { "type": "string" },
          "is_required": { "type": "boolean" }
        }
      }
    },
    "readiness_score": { "type": "number", "minimum": 0, "maximum": 1 },
    "required_unmet_count": { "type": "integer", "minimum": 0 }
  }
}
```
**Example:**
```json
{
  "case_id": "CASE-1042",
  "policy_id": "POL-ACME-72148",
  "evaluations": [
    { "criterion_id": "C1", "verdict": "met", "supporting_fact": "6 weeks PT + 8 weeks naproxen", "rationale": "Both conservative modalities documented with dates exceeding 6 weeks.", "is_required": true },
    { "criterion_id": "C2", "verdict": "unclear", "supporting_fact": null, "rationale": "No post-therapy follow-up note documenting persistent symptoms.", "is_required": true },
    { "criterion_id": "C3", "verdict": "not_met", "supporting_fact": "no red-flag deficits", "rationale": "Conditional path not triggered; not applicable.", "is_required": false }
  ],
  "readiness_score": 0.66,
  "required_unmet_count": 1
}
```

### 3.4 Authorization Packet
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "AuthorizationPacket",
  "type": "object",
  "required": ["case_id", "payer", "procedure", "letter_body", "justifications", "outstanding_items"],
  "properties": {
    "case_id": { "type": "string" },
    "payer": { "type": "string" },
    "procedure": { "type": "string" },
    "patient_ref": { "type": ["string", "null"] },
    "letter_body": { "type": "string" },
    "justifications": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["criterion_id", "statement"],
        "properties": {
          "criterion_id": { "type": "string" },
          "statement": { "type": "string" },
          "evidence_ref": { "type": ["string", "null"] }
        }
      }
    },
    "outstanding_items": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["criterion_id", "needed", "priority"],
        "properties": {
          "criterion_id": { "type": "string" },
          "needed": { "type": "string" },
          "priority": { "type": "string", "enum": ["high", "medium", "low"] }
        }
      }
    },
    "attachments_suggested": { "type": "array", "items": { "type": "string" } }
  }
}
```
**Example:**
```json
{
  "case_id": "CASE-1042",
  "payer": "Acme Health",
  "procedure": "Lumbar spine MRI without contrast",
  "patient_ref": "PT-7781",
  "letter_body": "Re: Prior authorization request for lumbar spine MRI (CPT 72148). The patient presents with chronic low back pain with left-sided radiculopathy of 4 months' duration. Conservative management criteria have been satisfied as detailed below...",
  "justifications": [
    { "criterion_id": "C1", "statement": "Patient completed 6 weeks of physical therapy and an 8-week NSAID trial (naproxen 500mg BID).", "evidence_ref": "PT note 2026-04-20; med list" }
  ],
  "outstanding_items": [
    { "criterion_id": "C2", "needed": "Follow-up note documenting persistent symptoms after conservative therapy.", "priority": "high" }
  ],
  "attachments_suggested": ["PT discharge summary", "Most recent office visit note"]
}
```

### 3.5 Decision Report
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "DecisionReport",
  "type": "object",
  "required": ["case_id", "recommendation", "approval_likelihood", "blockers", "rationale", "generated_at"],
  "properties": {
    "case_id": { "type": "string" },
    "recommendation": { "type": "string", "enum": ["ready_to_submit", "submit_with_caveats", "not_ready"] },
    "approval_likelihood": { "type": "string", "enum": ["high", "moderate", "low", "unknown"] },
    "blockers": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["criterion_id", "issue", "severity"],
        "properties": {
          "criterion_id": { "type": "string" },
          "issue": { "type": "string" },
          "severity": { "type": "string", "enum": ["blocking", "advisory"] }
        }
      }
    },
    "rationale": { "type": "string" },
    "generated_at": { "type": "string", "format": "date-time" }
  }
}
```
**Example:**
```json
{
  "case_id": "CASE-1042",
  "recommendation": "submit_with_caveats",
  "approval_likelihood": "moderate",
  "blockers": [
    { "criterion_id": "C2", "issue": "Persistent-symptoms documentation missing; add a follow-up note before submission.", "severity": "blocking" }
  ],
  "rationale": "All required conservative-therapy criteria are met; one required criterion (persistent symptoms) lacks documentation. Obtaining a single follow-up note would move this case to ready_to_submit.",
  "generated_at": "2026-06-03T17:40:00Z"
}
```

---

## SECTION 4 — MongoDB Collections

Database: `priorauth`. Four collections. Use a single Atlas M0 free cluster for the hackathon.

### `policies`
Stores payer medical-necessity policies, chunked and embedded for Atlas Vector Search.
```json
{
  "_id": "POL-ACME-72148",
  "payer": "Acme Health",
  "plan": "PPO",
  "procedure": "Lumbar spine MRI without contrast",
  "cpt_codes": ["72148"],
  "policy_version": "2026.1",
  "effective_date": "2026-01-01",
  "chunk_id": "chunk_ACME_72148_03",
  "text": "Coverage requires documentation of 6 weeks of conservative management including physical therapy and/or NSAIDs...",
  "embedding": [0.012, -0.041, 0.233, "...768 or 1536 dims..."],
  "structured_criteria": [
    { "criterion_id": "C1", "description": "≥6 weeks conservative therapy", "requirement_type": "required" }
  ],
  "source": "synthetic",
  "created_at": "2026-05-28T00:00:00Z"
}
```
**Indexes:** Atlas Vector Search index on `embedding` (cosine); compound index on `{payer:1, cpt_codes:1, effective_date:-1}` for metadata pre-filtering.

### `cases`
One document per patient PA case (the input + extracted clinical state).
```json
{
  "_id": "CASE-1042",
  "patient_ref": "PT-7781",
  "payer": "Acme Health",
  "plan": "PPO",
  "requested_procedure": { "name": "Lumbar spine MRI without contrast", "cpt_code": "72148" },
  "raw_note": "44yo with chronic LBP radiating to left leg x4 months...",
  "clinical_extraction": { "...ClinicalExtraction JSON from 3.1..." },
  "status": "analyzed",
  "created_by": "demo_user",
  "created_at": "2026-06-03T17:20:00Z",
  "is_synthetic": true
}
```
**Indexes:** `{status:1, created_at:-1}`; `{payer:1}`.

### `workflows`
An audit log of each agent run within a case — what ran, inputs/outputs hashes, timing, errors. This is what makes the system *explainable* and is a strong demo asset.
```json
{
  "_id": "WF-9001",
  "case_id": "CASE-1042",
  "run_id": "run_2026-06-03T17:20:11",
  "steps": [
    { "agent": "ClinicalAgent", "status": "ok", "latency_ms": 4200, "model": "gemini-2.5-pro", "tokens": 1840, "started_at": "2026-06-03T17:20:11Z" },
    { "agent": "PolicyAgent", "status": "ok", "latency_ms": 5100, "used_tools": ["mongodb-mcp:find", "vector_search"], "policy_id": "POL-ACME-72148" },
    { "agent": "GapAnalysisAgent", "status": "ok", "latency_ms": 3800 },
    { "agent": "PackageAgent", "status": "ok", "latency_ms": 6100 },
    { "agent": "DecisionAgent", "status": "ok", "latency_ms": 2200 }
  ],
  "total_latency_ms": 21400,
  "completed_at": "2026-06-03T17:20:33Z"
}
```
**Indexes:** `{case_id:1, run_id:-1}`.

### `results`
The final, persisted outputs the UI reads back — packet + decision per run.
```json
{
  "_id": "RES-1042-run1",
  "case_id": "CASE-1042",
  "run_id": "run_2026-06-03T17:20:11",
  "policy_requirements": { "...PolicyRequirements JSON 3.2..." },
  "gap_analysis": { "...GapAnalysis JSON 3.3..." },
  "authorization_packet": { "...AuthorizationPacket JSON 3.4..." },
  "decision_report": { "...DecisionReport JSON 3.5..." },
  "created_at": "2026-06-03T17:20:33Z"
}
```
**Indexes:** `{case_id:1, created_at:-1}`.

---

## SECTION 5 — Folder Structure

```
pruxel-priorauth-navigator/
├── README.md                     # Pitch, architecture diagram, setup, demo link. Judges read this first.
├── LICENSE                       # MIT/Apache-2.0. Put it in the GitHub "About" — required by the rules.
├── .env.example                  # Names of every env var, no secrets. Copy to .env locally.
├── .gitignore                    # Ignores .env, __pycache__, .venv, secrets, *.json keys.
├── requirements.txt              # Pinned deps (see Section 6).
├── pyproject.toml                # Optional: project metadata / tool config.
│
├── app/
│   ├── streamlit_app.py          # Frontend entry point. Upload note, pick payer, run, show results.
│   ├── components/
│   │   ├── case_form.py          # Input widgets: note textarea, payer/procedure selectors.
│   │   ├── results_view.py       # Renders gap table, packet letter, decision banner.
│   │   └── workflow_trace.py     # Renders the per-agent audit trace from `workflows`.
│   └── assets/
│       └── logo.png
│
├── agents/
│   ├── __init__.py
│   ├── navigator.py              # Builds the SequentialAgent pipeline + ADK Runner.
│   ├── clinical_agent.py         # LlmAgent + ClinicalExtraction output_schema + prompt.
│   ├── policy_agent.py           # LlmAgent + MongoDB MCP toolset + vector retrieval tool.
│   ├── gap_agent.py              # LlmAgent + GapAnalysis output_schema.
│   ├── package_agent.py          # LlmAgent + AuthorizationPacket output_schema.
│   ├── decision_agent.py         # LlmAgent + DecisionReport + post-hoc Python gate check.
│   └── prompts/
│       ├── clinical.md           # Versioned prompt text, loaded at runtime.
│       ├── policy.md
│       ├── gap.md
│       ├── package.md
│       └── decision.md
│
├── core/
│   ├── __init__.py
│   ├── config.py                 # Loads env, project id, region, Mongo URI, model names.
│   ├── schemas.py                # Pydantic models = the 5 JSON schemas (Section 3).
│   ├── mongo.py                  # PyMongo client, collection helpers, vector-search query.
│   ├── mcp_tools.py              # Builds the MongoDB McpToolset for ADK agents.
│   ├── embeddings.py             # Wraps Vertex text-embedding model for policy chunks.
│   └── pipeline.py               # Orchestration entry: run_case(note, payer, proc) -> result.
│
├── ingestion/
│   ├── load_policies.py          # Chunk + embed synthetic policies into `policies`.
│   └── synthetic/
│       ├── policies/*.md         # Hand-written fake payer policies.
│       └── notes/*.txt           # Hand-written fake clinical notes (3–5 cases).
│
├── scripts/
│   ├── create_vector_index.py    # Creates the Atlas vector search index via API.
│   └── seed_demo.py              # One-command demo data load.
│
├── tests/
│   ├── test_schemas.py           # Validate sample outputs against Pydantic models.
│   ├── test_pipeline.py          # Golden-case end-to-end smoke test.
│   └── fixtures/                 # Saved agent outputs for offline UI dev (no API calls).
│
├── deploy/
│   ├── Dockerfile                # Containerizes Streamlit + agents for Cloud Run.
│   └── cloudrun.md               # Deploy commands + env var notes.
│
└── docs/
    ├── architecture.md           # This document (or a trimmed version).
    └── demo_script.md            # 3-minute video shot list (see Section 7, Day 10).
```

---

## SECTION 6 — Google Cloud Setup Guide (Windows · VS Code · GitHub · beginner)

You'll use **Vertex AI** for Gemini (scores higher on "Google Cloud interaction" than an AI Studio key). Steps are copy-paste-able into VS Code's terminal (use Git Bash or PowerShell).

### 6.0 Install prerequisites (once)
1. **Python 3.11+** — install from python.org; check "Add to PATH." Verify: `python --version`.
2. **Node.js 22.12+ (or 23+)** — required because the MongoDB MCP server runs via `npx`. Verify: `node --version` and `npx --version`.
3. **Git** — git-scm.com. Verify: `git --version`.
4. **Google Cloud CLI (gcloud)** — download the Windows installer from cloud.google.com/sdk/docs/install. Verify: `gcloud --version`.
5. **VS Code** + the Python extension.

### 6.1 Create a Google Cloud project
1. Go to console.cloud.google.com → sign in.
2. Top bar → project dropdown → **New Project** → name it `pruxel-priorauth`. Note the **Project ID** (e.g., `pruxel-priorauth-123456`).
3. **Enable billing** on the project (free trial credits are fine; Vertex AI requires billing enabled even within free tier).

### 6.2 Authenticate gcloud locally
```bash
gcloud auth login
gcloud config set project pruxel-priorauth-123456
gcloud auth application-default login
```
The last command creates Application Default Credentials (ADC) so your Python code authenticates to Vertex AI with no key file. This is the secure, recommended path.

### 6.3 Enable required APIs
```bash
gcloud services enable aiplatform.googleapis.com run.googleapis.com artifactregistry.googleapis.com
```
(`aiplatform` = Vertex AI / Gemini; `run` + `artifactregistry` for deployment later.)

### 6.4 Configure Gemini via ADK (Vertex mode)
Create `.env` from `.env.example`:
```
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=pruxel-priorauth-123456
GOOGLE_CLOUD_LOCATION=us-central1
GEMINI_MODEL=gemini-2.5-pro
MONGODB_URI=mongodb+srv://<user>:<pass>@<cluster>.mongodb.net/?retryWrites=true&w=majority
MONGODB_DB=priorauth
```
ADK auto-loads `.env`. With `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, agents declared as `Agent(model="gemini-2.5-pro", ...)` call Gemini through Vertex AI using your ADC — no API key in code.

### 6.5 Configure ADK + the MongoDB MCP server
```bash
python -m venv .venv
# PowerShell:
.venv\Scripts\Activate.ps1
# Git Bash:
source .venv/Scripts/activate
pip install -r requirements.txt
```
Confirm ADK and npx are both on PATH inside the venv:
```bash
adk --version
npx --version
```
The MongoDB MCP server doesn't need separate install — `npx -y mongodb-mcp-server` fetches it on first run. ADK launches it for you via `McpToolset`.

**Wiring it in (the integration judges want to see), `core/mcp_tools.py`:**
```python
import os
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

def mongodb_toolset(read_only: bool = True) -> McpToolset:
    args = ["-y", "mongodb-mcp-server"]
    if read_only:
        args.append("--readOnly")
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command="npx",
                args=args,
                env={"MDB_MCP_CONNECTION_STRING": os.environ["MONGODB_URI"]},
            )
        )
    )
```
Attach `mongodb_toolset(read_only=True)` to PolicyAgent (queries), and `mongodb_toolset(read_only=False)` to the write-back path. Use `--readOnly` wherever the agent shouldn't mutate data — good security hygiene and a clean point to mention on camera.

### 6.6 Configure credentials summary
- **Gemini/Vertex:** ADC from `gcloud auth application-default login` (no key file). For Cloud Run, attach a service account with the **Vertex AI User** role instead.
- **MongoDB:** connection string in `MONGODB_URI` (env only, never committed).
- Everything secret lives in `.env` locally and in Cloud Run env vars / Secret Manager in prod. `.gitignore` must include `.env`.

### 6.7 Configure MongoDB Atlas
1. cloud.mongodb.com → create a **free M0 cluster** (pick the GCP `us-central1` region to keep data close to Vertex).
2. **Database Access** → add a user with a password (Atlas admin or readWrite on `priorauth`).
3. **Network Access** → add your current IP; add `0.0.0.0/0` temporarily for the demo if needed (note this in your security section — see Section 9).
4. Copy the **connection string** → paste into `MONGODB_URI`.
5. Run `python scripts/seed_demo.py` to load synthetic policies + cases.
6. Run `python scripts/create_vector_index.py` (or create it in the Atlas UI: Atlas Search → Create Index → JSON editor → vector index on `policies.embedding`, cosine, your embedding dimension).

### 6.8 Local development run
```bash
# 1. Smoke-test one agent in the ADK dev UI:
adk web agents
# 2. Run the full pipeline headless:
python -c "from core.pipeline import run_case; print(run_case_demo())"
# 3. Launch the app:
streamlit run app/streamlit_app.py
```
Open the Streamlit URL, paste a synthetic note, pick payer + procedure, click **Run Navigator**.

**`requirements.txt` starter:**
```
google-adk>=2.0
google-genai
google-cloud-aiplatform
pymongo[srv]
streamlit
pydantic>=2
python-dotenv
mcp
```

---

## SECTION 7 — Implementation Order (Day 1 → Day 12)

> Deadline note: you have ~10 days to June 11. Treat Days 1–10 as the real plan and Days 11–12 as buffer/polish you compress into the final 48 hours. If you start late, the **minimum path** is Days 1, 2, 3, 5, 6, 9, 10 — the rest is hardening.

**Day 1 — Foundations.**
- Build: repo, `.gitignore`, `.env`, venv, `requirements.txt`; create GCP project, enable APIs, ADC login; create Atlas M0 + user.
- Test: `gcloud auth application-default print-access-token` returns a token; PyMongo connects and inserts a hello doc.
- Output: a script that writes/reads one document in Atlas and one Gemini "hello" via Vertex.

**Day 2 — Data layer + synthetic content.**
- Build: `core/mongo.py`, `core/schemas.py`; write 3–5 synthetic clinical notes and 3 synthetic payer policies; `ingestion/load_policies.py` to chunk + embed; create the vector index.
- Test: vector search returns the right policy chunk for a query; schemas validate sample JSON.
- Output: `policies` populated and searchable; golden case docs in `cases`.

**Day 3 — Clinical Agent.**
- Build: `agents/clinical_agent.py` with `output_schema=ClinicalExtraction`, prompt in `prompts/clinical.md`.
- Test: run on each synthetic note via `adk web`; check every fact has a `source_span`.
- Output: valid `ClinicalExtraction` JSON for all golden cases.

**Day 4 — Policy Agent + MCP integration.**
- Build: `core/mcp_tools.py`; `agents/policy_agent.py` using the MongoDB MCP toolset + vector retrieval.
- Test: agent retrieves correct policy and emits normalized `criteria[]` with excerpts.
- Output: `PolicyRequirements` JSON, and a visible MCP tool-call in the ADK trace (screenshot this for the video).

**Day 5 — Gap + Decision Agents.**
- Build: `gap_agent.py`, `decision_agent.py` (+ the Python required-criterion gate).
- Test: feed Day 3 + Day 4 outputs; verify three-state verdicts and that "ready_to_submit" never appears with an unmet required criterion.
- Output: `GapAnalysis` + `DecisionReport` for golden cases.

**Day 6 — Package Agent + pipeline assembly.**
- Build: `package_agent.py`; `agents/navigator.py` SequentialAgent; `core/pipeline.py` `run_case()` persisting to `workflows` + `results`.
- Test: full end-to-end on one note in < ~30s; result documents written.
- Output: one command produces a complete packet + decision from a raw note.

**Day 7 — Streamlit frontend (core).**
- Build: `streamlit_app.py`, `case_form.py`, `results_view.py`.
- Test: input → run → gap table + letter + decision banner render correctly.
- Output: clickable demo on localhost.

**Day 8 — Explainability + polish.**
- Build: `workflow_trace.py` reading the `workflows` audit log; PDF export of the packet; loading states; the synthetic-data banner.
- Test: trace shows each agent, model, latency, and the MCP tool call.
- Output: a UI that visibly tells the agent story (this wins "Design").

**Day 9 — Deploy.**
- Build: `Dockerfile`; deploy to Cloud Run with a service account (Vertex AI User) and env vars; tighten Atlas network access.
- Test: hosted URL runs end-to-end from a clean browser (judges must be able to access it).
- Output: public hosted URL.

**Day 10 — README + demo video.**
- Build: README (problem, architecture diagram, Google Cloud + MongoDB MCP explanation, setup, hosted link), LICENSE in About; record < 3-min video showing the agent working and naming Google Cloud + the MongoDB MCP server.
- Test: a stranger can follow the README; video is under 3:00; repo is public with visible license.
- Output: submission-ready artifacts.

**Day 11 — Buffer / hardening.** Fix the worst bug, add 1–2 more golden cases, error handling on bad input, retry on Gemini timeouts.

**Day 12 — Final QA + submit.** Re-test hosted URL, re-watch video, confirm public repo + license + accessible URL, submit early.

---

## SECTION 8 — ASCII Architecture Diagrams

**End-to-end flow:**
```
                          ┌───────────────────────────┐
            USER  ───────▶│   Streamlit Frontend       │
   (clinic staff: paste   │  upload note · pick payer  │
    note, pick procedure) │  click "Run Navigator"     │
                          └─────────────┬──────────────┘
                                        │  run_case(note, payer, procedure)
                                        ▼
                          ┌───────────────────────────┐
                          │   core/pipeline.py         │
                          │   ADK Runner + Session     │
                          └─────────────┬──────────────┘
                                        ▼
        ┌───────────────────  NAVIGATOR (SequentialAgent)  ───────────────────┐
        │                                                                      │
        │  1) Clinical Agent ──▶ 2) Policy Agent ──▶ 3) Gap Agent ──▶          │
        │        (Gemini 2.5 Pro)     │ (Gemini 2.5 Pro)    (Gemini 2.5 Pro)   │
        │                             │                                        │
        │                  4) Package Agent ──▶ 5) Decision Agent              │
        │                     (Gemini 2.5 Pro)     (Gemini 2.5 Pro)            │
        └───────────────┬───────────────────────────────────┬─────────────────┘
                        │ (MCP tool calls + vector search)   │ (write results)
                        ▼                                     ▼
        ┌───────────────────────────┐         ┌───────────────────────────┐
        │  MongoDB MCP Server        │         │   MongoDB Atlas            │
        │  (npx mongodb-mcp-server)  │◀───────▶│   priorauth DB             │
        │  via ADK McpToolset        │         │   policies (vector index)  │
        └───────────────────────────┘         │   cases · workflows ·      │
                                               │   results                  │
                                               └─────────────┬──────────────┘
                                                             │ read back
                                                             ▼
                          ┌───────────────────────────┐
                          │  Streamlit Results View    │
                          │  gap table · packet letter │
                          │  decision banner · trace   │
                          └─────────────┬──────────────┘
                                        ▼
                                      USER
```

**Single-case data flow (state keys):**
```
raw_note ─▶ [Clinical] ─▶ clinical ─▶ [Policy] ─▶ policy ─▶ [Gap] ─▶ gaps
                                  │(vector search + MCP)
                                  ▼
                       gaps ─▶ [Package] ─▶ packet ─▶ [Decision] ─▶ decision
                                                                       │
                                                       results + workflows (persisted)
```

**Google Cloud topology:**
```
  [ Cloud Run: Streamlit + ADK ] ──ADC/SA──▶ [ Vertex AI: Gemini 2.5 Pro ]
            │                                  [ Vertex AI: embeddings ]
            │ MONGODB_URI (Secret Manager)
            ▼
  [ MongoDB Atlas M0 (GCP us-central1) ]
```

---

## SECTION 9 — Security Considerations

**HIPAA concerns.** Real clinical notes are Protected Health Information (PHI). HIPAA requires safeguards and, critically, **Business Associate Agreements (BAAs)** with any vendor that processes PHI. For a hackathon you will **not** have BAAs in place with Google Cloud, MongoDB Atlas, or anyone else, and you cannot get them in time. Therefore: **never put real PHI into this system during the hackathon.** Treat the whole build as a PHI-free demonstration.

**Synthetic data strategy (your core compliance posture for the hackathon).**
- All clinical notes and payer policies are **hand-authored synthetic content** — no real patients, no scraped proprietary payer documents. Mark every seeded document `"is_synthetic": true` / `"source": "synthetic"`.
- Show a persistent banner in the UI: *"Demo uses synthetic data only — not for clinical use."* Judges and graders see you took this seriously; it's a credibility signal, not a weakness.
- Keep secrets out of git (`.env` gitignored; Secret Manager in prod). Use `--readOnly` on the MCP server wherever writes aren't needed. Scope the Atlas DB user to `priorauth` only.
- Tighten Atlas network access after the demo (remove `0.0.0.0/0`); rotate the DB password before making the repo public.
- No PHI in logs: the `workflows` audit log stores latencies/agent names, not raw note text, in any shareable build.

**Future compliance roadmap (what you'd say to investors/judges about going real):**
1. Execute BAAs with Google Cloud and MongoDB (both offer HIPAA-eligible services under BAA).
2. Move PHI processing to HIPAA-eligible Vertex AI configurations; enable CMEK (customer-managed encryption keys), VPC Service Controls, and audit logging.
3. Encrypt at rest + in transit (Atlas does this; document it), field-level encryption for identifiers, and de-identification before LLM calls where feasible.
4. Role-based access control, SSO, least-privilege service accounts, and full access logging.
5. SOC 2 Type II program; a Designated Record Set / data-retention policy; breach-notification procedures.
6. Human-in-the-loop sign-off before any automated submission — keep a licensed clinician in the approval path.

---

## SECTION 10 — Self-Critique

**Weaknesses.**
- *Five LLM calls per case* = latency (~20–30s) and cost; a slow demo hurts the "Design" score. Sequential Gemini 2.5 Pro calls are the bottleneck.
- *Policy normalization is the hardest, least reliable step.* Real payer policies are messy; the Policy Agent's quality caps the whole system's accuracy.
- *No ground truth.* Without real adjudication outcomes, `approval_likelihood` is essentially a heuristic dressed up as a prediction. Be honest about this.
- *MCP usage can look superficial.* If the agent just does a `find()`, judges may see the MCP server as decoration. The integration needs to clearly *do work* (query policies, write results) and be visible in the trace.

**Risks.**
- Gemini occasionally returns JSON that doesn't validate → pipeline breaks mid-demo. Mitigate with `output_schema` + retry + a saved fixture fallback for the live demo.
- Atlas vector index misconfiguration (wrong dimension) silently returns nothing.
- Cloud Run cold starts + MCP server `npx` spin-up could time out on first request. Warm it before judging.
- Solo-founder time risk: the frontend + deploy + video always take longer than expected. Protect Days 9–10.

**Simplifications already baked in.**
- One database, one cluster, synthetic data, a handful of golden cases, no auth/multi-tenant, no real payer integration, no PDF parsing of real policy documents.

**Hackathon compromises.**
- Vector search over ~a few synthetic policies is trivially "right" — it demos well but doesn't prove scale.
- Sequential orchestration over the (more impressive) ADK 2.0 graph workflow, chosen for reliability over flash.

### Smallest viable architecture with a realistic chance of winning

The four criteria are equally weighted (Tech, Design, Impact, Idea). The winning move is **not** more agents — it's a tight, *visibly* agentic pipeline with an obvious story and a flawless 3-minute demo. Cut to this:

**Three agents, not five.** Merge Package + Decision into one "Output Agent," and fold Clinical extraction into the front of the pipeline. Keep:
1. **Clinical+Extraction Agent** — note → structured facts.
2. **Policy Agent** — MongoDB MCP + Atlas Vector Search → required criteria. *This is the agent that earns the MongoDB track points; make it the star.*
3. **Decision+Packet Agent** — gap analysis + letter + recommendation in one structured output.

**Keep the parts that score:**
- **MongoDB MCP server** wired via ADK `McpToolset`, visibly querying `policies` and writing `results` — names your partner integration explicitly. (MongoDB track + Tech.)
- **Atlas Vector Search** for policy retrieval — the MongoDB-specific capability judges want to see, not just CRUD.
- **Gemini 2.5 Pro on Vertex AI** — the Google Cloud interaction.
- **The agent-trace panel** — showing each agent, its model, and the MCP tool call. Explainability is the cheapest way to win "Design."
- **One killer before/after framing** — "30 minutes of staff work → 25 seconds" with a real-looking gap table and a generated medical-necessity letter. That's the "Impact" + "Idea" punch.

**Cut for the MVP:** the `workflows` audit collection (nice-to-have), PDF export, multi-case management, the fifth agent, and any feature that doesn't appear in the 3-minute video. Build exactly what the camera will show, make those three agents bulletproof on 3 golden cases, deploy it, and spend a disproportionate amount of time on the README and the demo video — because judges score what they can see and run, and most submissions lose on exactly that.

---

*Reminder for submission: public repo, visible license in the GitHub "About" section, demo video under 3 minutes that shows the agent working and names both Google Cloud (Vertex AI / Gemini) and the MongoDB MCP server, and a tested hosted URL judges can actually open.*