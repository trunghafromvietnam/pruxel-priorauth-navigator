<p align="center">
  <img src="frontend/assets/logo.png" alt="Pruxel PriorAuth Navigator" width="96"/>
</p>

<h1 align="center">Pruxel PriorAuth Navigator</h1>

<p align="center">
  A three-agent AI system that prepares prior-authorization requests:<br/>
  it reads the clinical note, checks every payer criterion, and drafts the authorization packet —<br/>
  so clinical staff review instead of assemble.
</p>

<p align="center">
  <b>Google Cloud Rapid Agent Hackathon 2026 · MongoDB track</b><br/>
  Built with Google ADK · Gemini 2.5 Flash · MongoDB Atlas + MongoDB MCP Server · Streamlit
</p>

> ⚠️ **Demo uses synthetic data only — not for clinical use.** This is decision support with a
> human in the loop, not an autonomous medical system.

---

## The problem

Prior authorization is one of the heaviest administrative burdens in US healthcare. Before many
procedures (an MRI, a specialty drug), staff must match the patient's chart against the payer's
coverage policy and write a justification letter. It is slow, repetitive, and unforgiving — a
single missing detail (e.g. "6 weeks of failed physical therapy") causes a denial that delays care.

## What it does

Given a clinical note, a requested procedure, and a payer, the Navigator runs three specialized
agents over shared session state:

| Agent | Job | Output |
|---|---|---|
| 🧾 **Clinical Agent** | Reads the free-text note | Structured facts (symptoms, treatments, durations), each tied to a quote from the note |
| 📚 **Policy Agent** | Retrieves the payer's policy from **MongoDB Atlas through the MongoDB MCP server** | A normalized checklist of coverage criteria |
| ⚖️ **Decision Agent** | Compares facts vs. criteria | Gap analysis with evidence, a drafted authorization letter, and a recommendation |

The final recommendation is one of **Ready to Submit · Submit with Caveats · Not Ready**, with a
readiness score, per-criterion verdicts, and "next best actions" listing exactly what
documentation is missing.

**Deterministic safety gate.** The final verdict is not left to the model: a plain-Python gate
guarantees the system can never report *Ready to Submit* while any required criterion is unmet or
unclear. The system fails safe by construction.

## Architecture

```
Streamlit workspace UI  (frontend/streamlit_app.py)
        │  subprocess + live progress stream
        ▼
run_case_cli.py ──▶ pipeline.py  (ADK SequentialAgent + safety gate + persistence)
                        │
        ┌───────────────┼────────────────┐
        ▼               ▼                ▼
  clinical_agent   policy_agent    decision_agent
        │               │                │
        ▼               ▼                ▼
   Gemini 2.5      MongoDB MCP      Gemini 2.5
     Flash          server ──▶ MongoDB Atlas
                                 (policies · cases · results)
```

- **Google ADK `SequentialAgent`** orchestrates the three sub-agents over shared session state.
- **Pydantic schemas** (`core/schemas.py`) force structured, validated output at every step.
- Database access is a **real MCP tool call** (`npx mongodb-mcp-server`), not a hard-coded query.
- Results persist to Atlas collections (`cases`, `workflows`, `results`) for auditability.

Full design doc: [`docs/architecture.md`](docs/architecture.md)

## Try it

- **Hosted demo:** _add your Streamlit Cloud URL here_
- **Demo video:** _add your video link here_

Pick a sample case (complete or incomplete documentation), press **Run Navigator**, and watch the
three agents work live. Compare CASE-003 (complete → green, Ready to Submit) with BAD-002
(incomplete → red, Not Ready, with the exact missing documentation listed).

## Run locally

**Prerequisites:** Python 3.11+, Node.js 20+ (for the MCP server), a MongoDB Atlas cluster, and a
Google AI Studio API key.

```bash
git clone https://github.com/trunghafromvietnam/pruxel-priorauth-navigator.git
cd pruxel-priorauth-navigator

python -m venv .venv
# Windows: .venv\Scripts\activate   ·   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` in the project root:

```properties
MONGODB_URI=mongodb+srv://USER:PASSWORD@yourcluster.mongodb.net/?retryWrites=true&w=majority
MONGODB_DB=priorauth
GOOGLE_API_KEY=your-google-ai-studio-key
GEMINI_MODEL=gemini-2.5-flash
GOOGLE_GENAI_USE_VERTEXAI=FALSE
```

Seed the synthetic payer policies into Atlas (once), then launch:

```bash
python scripts/seed_policies.py
streamlit run frontend/streamlit_app.py
```

Smoke-test the pipeline without the UI:

```bash
python -m core.pipeline
```

## Deploy (Streamlit Community Cloud)

1. Push this repo to GitHub (`.env` stays local — see `.gitignore`).
2. In MongoDB Atlas → Network Access, allow `0.0.0.0/0` (Streamlit Cloud IPs are dynamic).
3. On [share.streamlit.io](https://share.streamlit.io): **New app** → this repo → main file
   `frontend/streamlit_app.py`.
4. In **Advanced settings → Secrets**, paste the same five variables as the `.env` above
   (TOML format). Streamlit exposes them as environment variables, so no code changes are needed.
5. `packages.txt` installs Node.js on the server so the Policy Agent can launch the MongoDB MCP
   server with `npx`.

## Repository layout

```
agents/      clinical, policy, decision agents (ADK)
core/        pipeline, schemas, MCP wiring, subprocess entry
frontend/    Streamlit workspace UI + assets
data/        synthetic policies and sample cases
scripts/     one-time Atlas seeding
docs/        architecture deep-dive
```

## Honest limitations & roadmap

This is a hackathon build. It deliberately ships with a worklist-free, single-user UI and
synthetic data. The architecture was designed so the next steps are additive:

- **Atlas Vector Search** for semantic policy retrieval across many payers and plans
- Case queue / worklist, patient records, and attachment handling
- PDF export of the authorization packet
- "What would flip this to Ready" counterfactual suggestions
- Vertex AI deployment and EHR (FHIR) integration

## License

MIT — see [LICENSE](LICENSE).