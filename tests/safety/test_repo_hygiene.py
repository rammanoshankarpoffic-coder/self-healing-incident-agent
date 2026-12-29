"""Repo hygiene checks: no committed secrets, .env ignored, safe run plumbing."""
import re
from pathlib import Path

from src.safety.sanitize import _RULES

ROOT = Path(__file__).resolve().parents[2]
# sample_incidents/ and tests/ intentionally contain FAKE secrets used for masking tests.
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "output", "__pycache__",
             ".pytest_cache", "sample_incidents", "tests"}
SKIP_FILES = {
    "hardcore_benchmark_incident.json",
    "verification/BENCH-HARD-001/logs/logs.json",
}
HIGH_CONFIDENCE = {"PRIVATE_KEY", "AWS_KEY", "GITHUB_TOKEN", "GOOGLE_API_KEY",
                   "SLACK_TOKEN", "PAYMENT_KEY", "JWT", "API_KEY"}


def _text_files():
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        if (not p.is_file()
        or set(rel.parts) & SKIP_DIRS
        or p.name == ".env"
        or rel.as_posix() in SKIP_FILES):
            continue
        if p.stat().st_size > 1_000_000:
            continue
        try:
            yield rel, p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def test_no_high_confidence_secrets_committed():
    offenders = []
    for rel, text in _text_files():
        for label, pattern, _ in _RULES:
            if label in HIGH_CONFIDENCE and pattern.search(text):
                offenders.append("%s (%s)" % (rel, label))
    assert not offenders, "possible secrets committed: " + ", ".join(offenders)


def test_env_is_gitignored():
    lines = {l.strip() for l in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
    assert ".env" in lines


def test_env_example_has_no_secret_values():
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if re.search(r"(?i)(key|token|secret|password)$", key.strip()):
            assert value.strip() == "", "%s must be blank in .env.example" % key


def test_docker_files_keep_secrets_and_answers_out():
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in dockerignore and "expected_answer.json" in dockerignore
    assert "COPY .env" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_run_scripts_exist_and_take_incident_path():
    for name in ("run.sh", "run.bat"):
        assert "INCIDENT_PATH" in (ROOT / name).read_text(encoding="utf-8"), name
