"""Run with: python -m src.agent --incident <bundle folder> --out <output folder>"""
import argparse
import os
from pathlib import Path

from .orchestrator import investigate
from .assemble import assemble


def main():
    ap = argparse.ArgumentParser(prog="python -m src.agent",
                                 description="Read-only incident investigation agent")
    ap.add_argument("--incident", required=True, help="path to an incident bundle folder")
    ap.add_argument("--out", default=None, help="output folder (default output/<bundle name>)")
    ap.add_argument("--signal", default="", help="optional abnormal signal text")
    a = ap.parse_args()
    name = Path(a.incident).name
    out = a.out or str(Path("output") / name)

    tracker = None
    try:
        from src.outputs import UsageTracker
        tracker = UsageTracker(seed=int(os.getenv("LLM_SEED", "42"))).start()
    except Exception as e:
        print("usage tracker unavailable:", e)

    r = investigate(a.incident, a.signal, out)
    try:
        from .recommend import recommend
        from .llm import USAGE
        from . import deps

        r["recommendation"] = recommend(r)

        if r.get("recommendation"):
            deps.trace_log({
                "type": "recommendation",
                "action_type": r["recommendation"]["action_type"],
                "target": r["recommendation"]["target"],
                "applied_status": "NOT APPLIED",
            })
            print("RECOMMEND :", r["recommendation"]["action_type"], "->", r["recommendation"]["target"], "(NOT APPLIED)")

        r["usage"].update(USAGE.as_dict())
    except Exception as e:
        print("recommendation skipped:", e)
    pkg, warnings = assemble(r, name, out, tracker)

    rc = r["root_cause"]
    print("\nINCIDENT  :", r["incident"].get("symptom"))
    print("CAUSE     :", rc.get("underlying_cause"))
    print("CONFIDENCE:", rc.get("confidence"), "| missing:", rc.get("missing_evidence"))
    print("STATUS    :", pkg.status)
    print("Saved to  :", out)
    for w in warnings:
        print("WARNING   :", w)


if __name__ == "__main__":
    main()