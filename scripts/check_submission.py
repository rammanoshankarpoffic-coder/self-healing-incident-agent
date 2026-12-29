"""Level 2 submission self-check.  Run:  python scripts\\check_submission.py"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
FAILS = []


def check(name, ok, detail=""):
    if not ok:
        FAILS.append(name)
    print(("PASS  " if ok else "FAIL  ") + name + ("  (" + str(detail) + ")" if detail else ""))


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout.strip()


print("== 1. Git ==")
subprocess.run(["git", "fetch", "origin"], capture_output=True)
branch = git("rev-parse", "--abbrev-ref", "HEAD")
check("on branch main", branch == "main", branch)
check("local main equals origin/main (everything pushed and pulled)",
      git("rev-parse", "HEAD") == git("rev-parse", "origin/main"))
check("no uncommitted changes to tracked files",
      git("status", "--porcelain", "--untracked-files=no") == "")
tracked = git("ls-files").splitlines()
check(".env is not tracked", ".env" not in tracked)
check("no .cache files tracked", not any(t.startswith(".cache/") for t in tracked))
check("no temporary files tracked",
      not any(re.search(r"_part\.txt$|tools_spec", t) for t in tracked))

print("\n== 2. Code and docs ==")
check("src/agent/recommend.py exists", Path("src/agent/recommend.py").exists())
check("recommend.py forces NOT APPLIED",
      "NOT APPLIED" in Path("src/agent/recommend.py").read_text(encoding="utf-8"))
check("tests/fixtures/sample_recommendation.json exists",
      Path("tests/fixtures/sample_recommendation.json").exists())
check("README mentions Level 2",
      "Level 2" in Path("README.md").read_text(encoding="utf-8", errors="replace"))
check("requirements.txt has no 'pytestjinja2' typo",
      "pytestjinja2" not in Path("requirements.txt").read_text(encoding="utf-8"))
pdf = Path("docs/design-document.pdf")
data = pdf.read_bytes() if pdf.exists() else b""
check("design document PDF is a real file (over 20 KB)", len(data) > 20000, str(len(data)) + " bytes")
check("design document PDF is not truncated",
      data.startswith(b"%PDF") and b"%%EOF" in data[-1024:])
pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
if pages:
    check("design document is at most 4 pages", pages <= 4, str(pages) + " pages")
else:
    print("NOTE  could not count PDF pages automatically: open docs\\design-document.pdf and confirm 4 pages or fewer")
txt = ""
try:
    import zlib
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            txt += zlib.decompress(m.group(1)).decode("latin-1", "ignore")
        except Exception:
            pass
except Exception:
    pass

print("\n== 3. submission_outputs (11 incidents) ==")
EXPECTED = ["inc_001", "inc_002", "inc_003", "inc_004", "inc_005", "inc_006",
            "case_6a", "case_7a", "case_8a", "case_9a", "case_xa"]
FILES = ["package.json", "report.html", "trace.jsonl", "trace.html",
         "usage_declaration.json", "usage_declaration.md"]
base = Path("submission_outputs")
extra = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name not in EXPECTED) if base.exists() else []
check("exactly the 11 expected incident folders (no duplicates)", not extra, ", ".join(extra))
for inc in EXPECTED:
    d = base / inc
    missing = [f for f in FILES if not (d / f).exists()]
    if missing:
        check(inc + ": all 6 output files", False, "missing " + ", ".join(missing))
        continue
    try:
        pkg = json.loads((d / "package.json").read_text(encoding="utf-8"))
    except Exception as e:
        check(inc + ": package.json is valid JSON", False, str(e)[:60])
        continue
    rec = pkg.get("recommendation") or {}
    rc = pkg.get("root_cause") or {}
    usage = pkg.get("usage") or {}
    problems = []
    if pkg.get("status") != "pending_human_decision":
        problems.append("status")
    if rec.get("applied_status") != "NOT APPLIED":
        problems.append("applied_status")
    for k in ("target", "proposed_change", "validation_approach", "rollback"):
        if not str(rec.get(k, "")).strip():
            problems.append("recommendation." + k + " empty")
    if not rec.get("risks"):
        problems.append("no risks")
    if not rec.get("impacted_components"):
        problems.append("no impacted_components")
    if float(rc.get("confidence", 0) or 0) > 0.8:
        problems.append("confidence above 0.8")
    if not (usage.get("input_tokens") or 0) > 0:
        problems.append("usage shows 0 tokens")
    if "NOT APPLIED" not in (d / "report.html").read_text(encoding="utf-8", errors="replace"):
        problems.append("report.html has no NOT APPLIED badge")
    check(inc + ": package, recommendation and report",
          not problems,
          "; ".join(problems) or "conf %s, %s -> %s, tokens %s" % (
              rc.get("confidence"), rec.get("action_type"), rec.get("target"), usage.get("input_tokens")))

print("\n== 4. Secret scan of submission_outputs ==")
pats = [r"AIza[0-9A-Za-z_\-]{35}", r"BEGIN (RSA |EC )?PRIVATE KEY", r"acme-retail\.example",
        r"Pa55", r"Sftp-", r"Tr0ub4dor", r"S3cretRev", r"Pw-2026"]
user = os.environ.get("USERNAME", "")
if len(user) >= 3:
    pats.append(re.escape(user))
hits = []
for f in base.rglob("*"):
    if f.is_file():
        t = f.read_text(encoding="utf-8", errors="ignore")
        for p in pats:
            if re.search(p, t, re.I):
                hits.append(f.as_posix() + " ~ " + p)
check("no secrets, planted values or user name in outputs", not hits, "; ".join(hits[:3]))

print("\n== 5. Tests ==")
r = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
last = (r.stdout.strip().splitlines() or ["no output"])[-1]
check("pytest passes", r.returncode == 0 and "failed" not in last, last)

print("\n" + ("ALL AUTOMATIC CHECKS PASSED" if not FAILS else str(len(FAILS)) + " CHECK(S) FAILED: " + "; ".join(FAILS)))
print("""
Still to confirm by hand (a script cannot check these):
  [ ] Repo opens in a private browser window (public, or organizers added)
  [ ] Slides on Google Drive, 'Anyone with the link can view', opens in a private window
  [ ] Slide test count matches the pytest number above
  [ ] DEMO VIDEO recorded, uploaded (Drive or YouTube unlisted), link opens in a private window
  [ ] All 3 Unstop fields filled, then Submit; screenshot the confirmation""")