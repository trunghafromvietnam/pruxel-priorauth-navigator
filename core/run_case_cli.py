"""Subprocess entry point for the pipeline.

Reads one case as JSON on stdin, streams progress lines as each agent starts,
then prints the result JSON between markers. Streamlit calls this so the async +
MCP work runs in a clean main-thread process (reliable on Windows).
"""

import json
import sys

from core.pipeline import run_case

START = "===PRUXEL_RESULT_START==="
END = "===PRUXEL_RESULT_END==="


def _progress(agent_name):
    # one line per agent as it starts; Streamlit reads these live
    sys.stdout.write(f"PRUXEL_PROGRESS:{agent_name}\n")
    sys.stdout.flush()


def main():
    payload = json.loads(sys.stdin.read())
    result = run_case(
        payload["case_id"],
        payload["payer"],
        payload["procedure"],
        payload["note"],
        persist=payload.get("persist", True),
        progress=_progress,
    )
    sys.stdout.write(f"\n{START}\n")
    sys.stdout.write(json.dumps(result))
    sys.stdout.write(f"\n{END}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()