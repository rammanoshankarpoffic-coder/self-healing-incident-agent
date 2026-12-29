"""Zero-dependency HTTP & SSE backend for the Incident Intelligence Platform."""
from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from src.agent import deps
from src.agent.assemble import assemble
from src.agent.llm import USAGE, get_model_config_status
from src.agent.orchestrator import investigate
from src.agent.recommend import recommend
from src.outputs import UsageTracker
from src.safety.validator import validate_outputs
from src.web.decisions import load_decision_record, record_human_decision

ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = Path(__file__).resolve().parent / "static"

_RUN_LOCK = threading.Lock()
_ACTIVE_RUNS: dict[str, dict[str, Any]] = {}


def _safe_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]", "_", (raw or "").strip())
    return cleaned.strip("._") or f"run_{int(time.time())}"


def _safe_subpath(base: Path, rel: str) -> Path:
    candidate = (base / rel).resolve()
    base_res = base.resolve()
    if candidate != base_res and base_res not in candidate.parents:
        raise ValueError(f"Path escapes allowed root: {rel}")
    return candidate


def _discover_bundles() -> list[dict[str, Any]]:
    bundles: list[dict[str, Any]] = []
    candidates: list[Path] = []
    for folder in (ROOT / "sample_incidents", ROOT / "verification"):
        if folder.exists():
            for child in sorted(folder.iterdir()):
                if child.is_dir() and not child.name.startswith("_"):
                    if any((child / sub).exists() for sub in ("alerts", "logs", "meta", "changes")):
                        candidates.append(child)
    for b in candidates:
        files = [f for f in b.rglob("*") if f.is_file()]
        cats = sorted({f.relative_to(b).parts[0] for f in files if len(f.relative_to(b).parts) > 1})
        bundles.append({
            "id": b.name,
            "name": b.name,
            "path": b.relative_to(ROOT).as_posix(),
            "files_count": len(files),
            "categories": cats,
        })
    return bundles


def _scan_investigations() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    search_roots = [ROOT / "verification", ROOT / "output", ROOT / "submission_outputs"]
    for sr in search_roots:
        if not sr.exists():
            continue
        for child in sorted(sr.iterdir()):
            if not child.is_dir() or child.name.startswith("_"):
                continue
            pkg_file = child / "package.json"
            if not pkg_file.exists():
                continue
            try:
                pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            inv_id = f"{sr.name}/{child.name}"
            inc = pkg.get("incident") or {}
            rc = pkg.get("root_cause") or {}
            usage = pkg.get("usage") or {}
            found[inv_id] = {
                "id": inv_id,
                "incident_id": inc.get("incident_id", child.name),
                "title": inc.get("signal_summary", child.name),
                "severity": (inc.get("severity") or {}).get("level", "unknown"),
                "status": "completed",
                "affected_systems": inc.get("blast_radius") or [inc.get("first_affected_component", "unknown")],
                "first_affected_component": inc.get("first_affected_component", "unknown"),
                "confidence": rc.get("confidence"),
                "verified": bool(rc and rc.get("claims")),
                "duration_s": usage.get("wall_clock_seconds"),
                "updated_at": pkg.get("created_at", ""),
                "out_dir": child.relative_to(ROOT).as_posix(),
                "has_html": (child / "report.html").exists(),
                "has_md": (child / "report.md").exists(),
            }
    with _RUN_LOCK:
        for run_id, run in _ACTIVE_RUNS.items():
            found[run_id] = {
                "id": run_id,
                "incident_id": run.get("incident_id", run_id),
                "title": run.get("signal") or run.get("bundle_name", run_id),
                "severity": run.get("severity", "pending"),
                "status": run.get("status", "running"),
                "affected_systems": run.get("affected_systems", []),
                "first_affected_component": run.get("first_affected_component", "pending"),
                "confidence": run.get("confidence"),
                "verified": run.get("verified", False),
                "duration_s": round(time.time() - run["started_at"], 1) if run.get("status") == "running" else run.get("duration_s"),
                "updated_at": run.get("updated_at", ""),
                "out_dir": run.get("out_dir", ""),
                "has_html": (ROOT / run["out_dir"] / "report.html").exists() if run.get("out_dir") else False,
                "has_md": (ROOT / run["out_dir"] / "report.md").exists() if run.get("out_dir") else False,
            }
    return found


def _load_investigation_detail(inv_id: str) -> dict[str, Any] | None:
    all_inv = _scan_investigations()
    meta = all_inv.get(inv_id)
    if meta is None:
        return None
    out_path = _safe_subpath(ROOT, meta["out_dir"])
    detail: dict[str, Any] = {"meta": meta, "package": None, "level1_result": None, "report_html": "", "report_md": "", "validation": None, "events": []}
    if (out_path / "package.json").exists():
        detail["package"] = json.loads((out_path / "package.json").read_text(encoding="utf-8"))
        detail["validation"] = validate_outputs(out_path)
        detail["human_decision"] = load_decision_record(out_path)
    if (out_path / "level1_result.json").exists():
        detail["level1_result"] = json.loads((out_path / "level1_result.json").read_text(encoding="utf-8"))
    if (out_path / "report.html").exists():
        detail["report_html"] = (out_path / "report.html").read_text(encoding="utf-8")
    if (out_path / "report.md").exists():
        detail["report_md"] = (out_path / "report.md").read_text(encoding="utf-8")
    with _RUN_LOCK:
        if inv_id in _ACTIVE_RUNS:
            detail["events"] = list(_ACTIVE_RUNS[inv_id].get("events", []))
    return detail


def _start_investigation_run(bundle_path: str, signal: str, incident_id: str | None = None) -> dict[str, Any]:
    bpath = _safe_subpath(ROOT, bundle_path)
    if not bpath.exists() or not bpath.is_dir():
        raise FileNotFoundError(f"Bundle not found: {bundle_path}")
    inc_name = _safe_id(incident_id or bpath.name)
    run_id = f"output/{inc_name}_{int(time.time())}"
    out_rel = run_id
    out_abs = _safe_subpath(ROOT, out_rel)
    out_abs.mkdir(parents=True, exist_ok=True)

    run_rec: dict[str, Any] = {
        "id": run_id,
        "incident_id": inc_name,
        "bundle_name": bpath.name,
        "signal": signal,
        "status": "running",
        "started_at": time.time(),
        "updated_at": "",
        "out_dir": out_rel,
        "events": [],
    }
    with _RUN_LOCK:
        _ACTIVE_RUNS[run_id] = run_rec

    def _on_event(ev: dict[str, Any]) -> None:
        with _RUN_LOCK:
            run_rec["events"].append(ev)

    def _worker() -> None:
        try:
            tracker = UsageTracker(seed=int(os.getenv("LLM_SEED", "42"))).start()
            r = investigate(str(bpath), signal, str(out_abs), event_callback=_on_event)
            _on_event({"t": round(time.time() - run_rec["started_at"], 2), "event": "stage_start", "stage": "remediation_planning"})
            try:
                r["recommendation"] = recommend(r)
                r["usage"].update(USAGE.as_dict())
            except Exception as exc:
                _on_event({"t": round(time.time() - run_rec["started_at"], 2), "event": "warning", "message": f"recommendation skipped: {exc}"})
            _on_event({"t": round(time.time() - run_rec["started_at"], 2), "event": "stage_complete", "stage": "remediation_planning"})
            _on_event({"t": round(time.time() - run_rec["started_at"], 2), "event": "stage_start", "stage": "report_generation"})
            pkg, _warnings = assemble(r, inc_name, str(out_abs), tracker)
            _on_event({"t": round(time.time() - run_rec["started_at"], 2), "event": "stage_complete", "stage": "report_generation"})
            with _RUN_LOCK:
                run_rec["status"] = "completed"
                run_rec["duration_s"] = round(time.time() - run_rec["started_at"], 2)
                run_rec["severity"] = pkg.incident.severity.level
                run_rec["first_affected_component"] = pkg.incident.first_affected_component
                run_rec["affected_systems"] = pkg.incident.blast_radius
                run_rec["confidence"] = pkg.root_cause.confidence if pkg.root_cause else None
                run_rec["verified"] = bool(pkg.root_cause and pkg.root_cause.claims)
                run_rec["updated_at"] = pkg.created_at
            _on_event({"t": run_rec["duration_s"], "event": "run_finished", "status": "completed"})
        except Exception as exc:
            with _RUN_LOCK:
                run_rec["status"] = "failed"
                run_rec["error"] = str(exc)
                run_rec["duration_s"] = round(time.time() - run_rec["started_at"], 2)
            _on_event({"t": run_rec["duration_s"], "event": "run_finished", "status": "failed", "error": str(exc)})

    threading.Thread(target=_worker, daemon=True).start()
    return {"run_id": run_id, "incident_id": inc_name, "status": "running", "out_dir": out_rel}


class PlatformHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return  # suppress noisy default stderr logs

    def _send(self, status: int, content_type: str, body: bytes, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        self._send(status, "application/json; charset=utf-8", json.dumps(payload, indent=2, default=str).encode("utf-8"))

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 5_000_000:
            raise ValueError("Invalid request body length")
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == "/" or path == "/index.html":
            html = (STATIC_DIR / "index.html").read_bytes()
            return self._send(200, "text/html; charset=utf-8", html)

        if path.startswith("/assets/"):
            rel = path[len("/assets/"):]
            try:
                fpath = _safe_subpath(STATIC_DIR, rel)
            except ValueError:
                return self._send_json(403, {"error": "forbidden"})
            if not fpath.exists() or not fpath.is_file():
                return self._send_json(404, {"error": "not found"})
            ctype = "text/css; charset=utf-8" if fpath.suffix == ".css" else (
                "application/javascript; charset=utf-8" if fpath.suffix == ".js" else "application/octet-stream"
            )
            return self._send(200, ctype, fpath.read_bytes())

        if path == "/api/health":
            all_inv = _scan_investigations()
            active = sum(1 for v in all_inv.values() if v["status"] == "running")
            return self._send_json(200, {
                "status": "healthy",
                "tools_real": deps.TOOLS_REAL,
                "tools": [t["name"] for t in deps.list_tools()],
                "active_investigations": active,
                "total_investigations": len(all_inv),
                "models": get_model_config_status(),
            })

        if path == "/api/bundles":
            return self._send_json(200, {"bundles": _discover_bundles()})

        if path.startswith("/api/investigations/") and path.endswith("/decision"):
            inv_id = path[len("/api/investigations/"):-len("/decision")].strip("/")
            detail = _load_investigation_detail(inv_id)
            if not detail:
                return self._send_json(404, {"error": "investigation not found"})
            return self._send_json(200, detail.get("human_decision") or load_decision_record(_safe_subpath(ROOT, detail["meta"]["out_dir"])))

        if path == "/api/models/config":
            return self._send_json(200, get_model_config_status())

        if path == "/api/investigations":
            items = list(_scan_investigations().values())
            completed = [x for x in items if x["status"] == "completed"]
            durations = [x["duration_s"] for x in completed if isinstance(x.get("duration_s"), (int, float))]
            metrics = {
                "total": len(items),
                "active": sum(1 for x in items if x["status"] == "running"),
                "completed": len(completed),
                "failed": sum(1 for x in items if x["status"] == "failed"),
                "verified": sum(1 for x in completed if x.get("verified")),
                "avg_duration_s": round(sum(durations) / len(durations), 2) if durations else None,
            }
            return self._send_json(200, {"metrics": metrics, "investigations": items})

        if path.startswith("/api/investigations/") and path.endswith("/stream"):
            inv_id = path[len("/api/investigations/"):-len("/stream")].strip("/")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            sent = 0
            for _ in range(1800):
                with _RUN_LOCK:
                    run = _ACTIVE_RUNS.get(inv_id)
                    events = list(run.get("events", [])) if run else []
                    status = run.get("status") if run else "completed"
                while sent < len(events):
                    msg = f"data: {json.dumps(events[sent], default=str)}\n\n".encode("utf-8")
                    self.wfile.write(msg)
                    self.wfile.flush()
                    sent += 1
                if status in ("completed", "failed"):
                    self.wfile.write(f"data: {json.dumps({'event': 'stream_end', 'status': status})}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    break
                time.sleep(0.4)
            return

        if path.startswith("/api/investigations/") and path.endswith("/decision"):
            inv_id = path[len("/api/investigations/"):-len("/decision")].strip("/")
            detail = _load_investigation_detail(inv_id)
            if not detail:
                return self._send_json(404, {"error": "investigation not found"})
            return self._send_json(200, detail.get("human_decision") or load_decision_record(_safe_subpath(ROOT, detail["meta"]["out_dir"])))

        if path.startswith("/api/investigations/"):
            inv_id = path[len("/api/investigations/"):].strip("/")
            try:
                detail = _load_investigation_detail(inv_id)
            except ValueError:
                return self._send_json(403, {"error": "invalid investigation id"})
            if detail is None:
                return self._send_json(404, {"error": "investigation not found"})
            return self._send_json(200, detail)

        if path.startswith("/api/export/"):
            parts = path[len("/api/export/"):].rsplit("/", 1)
            if len(parts) != 2:
                return self._send_json(400, {"error": "invalid export path"})
            inv_id, fmt = parts
            fname = {"html": "report.html", "md": "report.md", "json": "package.json"}.get(fmt)
            if not fname:
                return self._send_json(400, {"error": "unsupported format"})
            detail = _load_investigation_detail(inv_id)
            if not detail:
                return self._send_json(404, {"error": "not found"})
            out_dir = _safe_subpath(ROOT, detail["meta"]["out_dir"])
            fpath = out_dir / fname
            if not fpath.exists():
                return self._send_json(404, {"error": f"{fname} not found"})
            ctype = "text/html; charset=utf-8" if fmt == "html" else ("text/markdown; charset=utf-8" if fmt == "md" else "application/json; charset=utf-8")
            return self._send(200, ctype, fpath.read_bytes(), {"Content-Disposition": f'attachment; filename="{_safe_id(inv_id)}_{fname}"'})

        return self._send_json(404, {"error": "endpoint not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/investigations/start":
            try:
                body = self._read_json_body()
                bundle_path = str(body.get("bundle_path") or "").strip()
                signal = str(body.get("signal") or "").strip()
                incident_id = body.get("incident_id")
                if not bundle_path:
                    return self._send_json(400, {"error": "bundle_path is required"})
                run = _start_investigation_run(bundle_path, signal, incident_id)
                return self._send_json(202, run)
            except ValueError as exc:
                return self._send_json(400, {"error": str(exc)})
            except FileNotFoundError as exc:
                return self._send_json(404, {"error": str(exc)})
            except Exception as exc:
                return self._send_json(500, {"error": str(exc)})

        if path.startswith("/api/investigations/") and path.endswith("/decision"):
            inv_id = urllib.parse.unquote(path[len("/api/investigations/"):-len("/decision")].strip("/"))
            detail = _load_investigation_detail(inv_id)
            if not detail:
                return self._send_json(404, {"error": "investigation not found"})
            try:
                body = self._read_json_body()
                out_dir = _safe_subpath(ROOT, detail["meta"]["out_dir"])
                rec = record_human_decision(
                    out_dir,
                    decision=body.get("decision", ""),
                    reviewer=body.get("reviewer", "human_operator"),
                    reason=body.get("reason", ""),
                    additional_investigation_details=body.get("additional_investigation_details", ""),
                )
                return self._send_json(200, rec)
            except ValueError as exc:
                return self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                return self._send_json(500, {"error": str(exc)})

        if path == "/api/models/config":
            try:
                body = self._read_json_body()
                allowed = {
                    "LLM_PROVIDER": "provider",
                    "LLM_MODEL": "primary_model",
                    "LLM_REASONING_MODEL": "reasoning_model",
                    "LLM_STRUCTURED_MODEL": "structured_model",
                    "LLM_FALLBACK_MODELS": "fallback_models",
                }
                for env_k in allowed:
                    if env_k in body and isinstance(body[env_k], str) and body[env_k].strip():
                        os.environ[env_k] = body[env_k].strip()
                return self._send_json(200, get_model_config_status())
            except Exception as exc:
                return self._send_json(400, {"error": str(exc)})

        return self._send_json(404, {"error": "endpoint not found"})


def create_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), PlatformHandler)


def main() -> None:
    ap = argparse.ArgumentParser(description="Self-Healing Incident Intelligence Platform Web Server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    srv = create_server(args.host, args.port)
    print(f"Incident Intelligence Platform running at http://{args.host}:{args.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        srv.shutdown()


if __name__ == "__main__":
    main()
