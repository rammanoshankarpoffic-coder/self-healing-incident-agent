"""Loads playbooks from playbooks/*.yaml and picks the best ones for an incident.

To add a new failure class: drop a new YAML file in playbooks/. No code changes.
Matching only uses the keywords written inside the YAML files, so nothing about
specific incidents is hard-coded here.
"""
from pathlib import Path
import re
import yaml

PLAYBOOK_DIR = Path(__file__).resolve().parents[2] / "playbooks"


def load_playbooks(directory: Path = PLAYBOOK_DIR) -> dict[str, dict]:
    books = {}
    for f in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        if data and "id" in data:
            books[data["id"]] = data
    return books


def rank_playbooks(text: str, books: dict[str, dict] | None = None) -> list[tuple[str, int]]:
    """Score each playbook by how many of its match_signals appear in the text."""
    books = books or load_playbooks()
    low = text.lower()
    scores = []
    for pid, pb in books.items():
        signals = pb.get("match_signals") or []
        score = sum(1 for s in signals if re.search(re.escape(str(s).lower()), low))
        if score > 0:
            scores.append((pid, score))
    return sorted(scores, key=lambda x: -x[1])


def select_playbooks(text: str, top_n: int = 2) -> list[dict]:
    """Top matching playbooks, always followed by the generic fallback."""
    books = load_playbooks()
    chosen = [books[pid] for pid, _ in rank_playbooks(text, books)[:top_n]]
    if "generic" in books:
        chosen.append(books["generic"])
    return chosen


def hypotheses_from(playbooks: list[dict]) -> list[dict]:
    """Flatten playbook hypothesis templates, tagging the source playbook."""
    out, seen = [], set()
    for pb in playbooks:
        for h in pb.get("hypothesis_templates", []):
            key = (pb["id"], h["id"])
            if key in seen:
                continue
            seen.add(key)
            out.append({**h, "playbook": pb["id"], "failure_domain": pb.get("failure_domain")})
    return out