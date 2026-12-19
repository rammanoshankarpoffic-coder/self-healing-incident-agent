"""Run with: python -m src.agent --incident <bundle folder> --out <output folder>"""
import argparse
from pathlib import Path

from .orchestrator import investigate


def main():
    ap = argparse.ArgumentParser(prog="python -m src.agent",
                                 description="Read-only incident investigation agent")
    ap.add_argument("--incident", required=True, help="path to an incident bundle folder")
    ap.add_argument("--out", default=None, help="output folder (default output/<bundle name>)")
    ap.add_argument("--signal", default="", help="optional abnormal signal text")
    a = ap.parse_args()
    out = a.out or str(Path("output") / Path(a.incident).name)
    r = investigate(a.incident, a.signal, out)
    rc = r["root_cause"]
    print("\nINCIDENT  :", r["incident"].get("symptom"))
    print("CAUSE     :", rc.get("underlying_cause"))
    print("CONFIDENCE:", rc.get("confidence"), "| missing:", rc.get("missing_evidence"))
    print("USAGE     :", r["usage"])
    print("Saved to  :", out)


if __name__ == "__main__":
    main()