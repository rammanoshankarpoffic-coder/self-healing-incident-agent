# src/tools: read-only investigation tools (Person B)

Everything here only **reads**. There is no write/delete/restart function. Any attempt
(path outside the bundle, write-mode open, `deny_write`) raises `GuardViolation` and is
logged as a `guard_violation` event.

## Assumed incident bundle format

A bundle is one folder. Sub-folders are found by **name alias** (case-insensitive,
`-`/space = `_`); a single file at the root with the same stem also works
(e.g. `alerts.json`). Anything unrecognised is still reachable via `read_file`.

```
<bundle>/
  alerts/          *.json *.jsonl *.csv *.yaml
  logs/            *.log *.txt *.out *.err *.jsonl *.json   (one file per component, or mixed)
  metrics/         *.csv *.json *.jsonl
  runs/            pipeline run metadata  *.json *.jsonl *.csv
  changes/         deploys, config changes, tickets  *.json *.jsonl *.csv
  config/          any text/yaml/json/sql/ini file (read via get_config / read_file)
  repo/            real git repo (repo/.git)  OR  commits.jsonl + files/
  past_incidents/  *.json *.yaml *.md *.txt
  dependencies.yaml  (or dependency_map.*, lineage.*; json/yaml/csv/txt/mermaid/dot)
  meta.yaml        optional: incident id, window, platform name
  expected_answer.json   SAMPLE BUNDLES ONLY - never read by the agent (guard blocks it)
```

| Category | Aliases |
|---|---|
| alerts | alerts, alert, alarms |
| logs | logs, log, application_logs, app_logs |
| metrics | metrics, metric, monitoring |
| runs | runs, run_metadata, run_history, pipeline_runs, executions, jobs |
| changes | changes, change_history, changelog, deployments, deploys, tickets |
| config | config, configs, configuration, conf, settings |
| repo | repo, repository, git, source, code |
| past_incidents | past_incidents, postmortems, incident_history, history, kb |
| dependencies | dependencies, dependency_map, deps, lineage, topology |
| meta | meta, metadata, manifest |

### Record normalization

Every alert/log/metric/run/change/past-incident becomes a `Record`:
`timestamp` (ISO-8601 UTC or `""`), `component`, `severity`
(DEBUG/INFO/WARNING/ERROR/CRITICAL), `message`, `source_ref`, `category`, `raw`.

Field aliases (first match wins, top-level before nested, nested up to 2 levels, e.g. GCP
`resource.labels.service_name`, `jsonPayload.message`):

| Field | Aliases |
|---|---|
| timestamp | timestamp, ts, time, @timestamp, event_time, datetime, start_time, started_at, startTime, startsAt, occurred_at, created_at, createTime, date, updated_at |
| component | component, service, service_name, pipeline, pipeline_name, dag_id, job, job_name, resource, system, table, logger, app, module, source |
| severity | severity, level, lvl, log_level |
| message | message, msg, text, textPayload, description, summary, error_message, error, detail, body, reason, event (fallback: `k=v` of scalar fields) |

- Timestamps: ISO-8601 (Z / offsets / comma or dot fractions), epoch s/ms, a few common
  formats. **Naive timestamps are assumed UTC.**
- `source_ref`: `logs/etl.log:12-15` (line range), `alerts/a.json#3` (item no.), `alerts/a.csv:7` (csv line).
- Plain-text logs: `<ts> [LEVEL] [component] message`. Lines without a timestamp
  (stack traces) are appended to the previous record. JSON lines inside `.log` files are parsed.
  If no component is found in the line, the **file name** (or parent folder) is used.
- JSON/YAML: a top-level list, or a dict wrapping a list under keys like `alerts`, `events`,
  `runs`, `commits`, `data`, `items`... (see `WRAPPER_KEYS`); otherwise the dict is one record.
- Records are sorted by time; records without a timestamp come last in file order.

### Dependency map (direction = data flows upstream -> downstream)

Accepted shapes:
```yaml
loader:   {upstream: [raw_ingest], downstream: [dashboard]}   # also depends_on / feeds / inputs / outputs ...
dashboard: [loader]                                           # list = depends_on (upstream)
```
```json
{"edges": [{"from": "a", "to": "b"}]}      // also source/target, upstream/downstream
{"nodes": [{"name": "x", "upstream": ["w"]}]}
```
Plain text / mermaid / dot: `a -> b -> c`.

### Repo

Either a real git repo in `repo/` (read through allow-listed `git log`/`git show`), or, for
sample bundles (a nested `.git` cannot be committed), `repo/commits.jsonl`
(`sha, author, date, message, files/diff`) plus `repo/files/`.

## Tools (entry point: `registry.py`)

```python
from src.tools.registry import load_bundle, call_tool, list_tools
load_bundle("sample_incidents/<name>")        # select the bundle
r = call_tool("search_logs", query="permission denied", component="loader")   # -> ToolResult
list_tools()                                   # [{name, description, args_schema}]
```

`call_tool` never raises: bad tool/args, guard blocks and tool bugs come back as `content="ERROR: ..."`.
Every result passes through `make_result` (clip -> sanitize -> ToolResult). Each content line starts
with its own `[source_ref]` so the agent can cite exact lines.

| Tool | Args | Notes |
|---|---|---|
| list_alerts | severity (min), component, time_range, limit | chronological, compact |
| group_alerts | window_minutes=30, similarity=0.5, max_groups | alerts of the same component or similar message within the window, or dependency-linked components within 3x the window; shows most-upstream component and hints between groups |
| search_logs | query, component, time_range, severity (min), limit | terms are AND, quote phrases, `re:<regex>`; component is forgiving; with a query keeps the most severe, without one the most recent lines |
| get_changes | since, until, component, limit | deployments / config changes / tickets from `changes/`; newest kept |
| read_file | path, start_line, end_line, max_lines | line-numbered; directory path lists files; guard-checked |
| get_config | component, key, max_files | file-name match first, else files mentioning the component |
| get_run_history | pipeline, status, limit | per-pipeline last success + failing streak, then latest runs |
| get_dependencies | component, direction=upstream\|downstream\|both, depth | hop distances; suggests close names if unknown |
| search_past_incidents | query, limit | keyword relevance; shows past root cause / resolution (a hint, not proof) |
| git_log | path, since, until, author, grep, limit | real `repo/.git` or `repo/commits.jsonl`; newest first |
| git_show | commit, path, max_lines | message, files, diff; HEAD / HEAD~N / short hash |
| build_timeline | time_range, component, sources, min_log_severity, limit | merges alerts, logs, changes, runs, commits by time; keeps high-priority events if over limit |

Git safety: only `git log` and `git show` can run (allow-list, `shell=False`), inputs are validated, external
diff/textconv/fsmonitor/pager are disabled. Any other git subcommand is a logged guard violation.

`time_range` = `"start/end"` ISO (either side optional). Component names are matched case-insensitively
with `-`/space = `_`; exact names are needed to link alerts to the dependency map.

### Sanitizer wiring

`_stubs.py` uses an identity stub until `src.safety` exposes a callable `sanitize(text)`; then it is
picked up automatically (fail-closed if it raises). `_stubs.sanitizer()[0]` says which one is active.

### Trace wiring

Guard violations are kept in memory and logged. To get them into `trace.jsonl`, call
`guard.set_trace_hook(trace.log)` once at startup.

## Known limits

- Log parsing is heuristic: the component is guessed from `[name]` / `name_x:` or the file name; lines without
  a timestamp are merged into the previous record; timestamps without a timezone are assumed UTC.
- Alerts link to the dependency map only if component names match (case and `-`/`_` ignored). In
  `comp: [list]` the list means depends_on (upstream).
- `search_past_incidents` is keyword-only (no synonyms).
- The loader was tested on our synthetic formats; an unknown file type is skipped with a warning (still readable
  via `read_file`). `bundle.warnings` are not shown to the agent.
- Tool output is clipped (8000 characters); `read_file` reads at most 2 MB per file.
- The guard protects what the tools do; it is not an OS sandbox. New tools must read files only through
  `bundle.read_text` / `PathGuard`.

## Code map

| File | Role |
|---|---|
| `guard.py` | PathGuard (bundle jail, blocked files), `safe_open`, `deny_write`, violation log + `set_trace_hook` |
| `normalize.py` | timestamp parsing, field aliases, `Record`, dependency-graph parsing |
| `loaders.py` | per-format loaders; `register_loader` to add a format |
| `bundle.py` | `Bundle`: discovery, `records(category)`, `read_text`, `dependency_edges`, repo info |
| `base.py` / `common.py` / `graph.py` / `_stubs.py` | tool registration, ToolResult building + formatting, dependency graph, sanitizer hookup |
| `registry.py` + `alerts.py logs.py changes.py files.py runs.py deps.py incidents.py gitops.py timeline.py` | tool entry point and the tools |

## How to extend

- **New file format**: `@register_loader(".ext")` in `loaders.py` (yield `(loc, payload)`).
- **New folder name / field name**: add to `CATEGORY_ALIASES` (bundle.py) or the `*_KEYS` tuples (normalize.py).
- **New category**: add to `CATEGORY_ALIASES` and `RECORD_CATEGORIES`.
- **New tool**: add `@tool(name, description, properties, required)` in a module and import it in `registry.py`.

## Tests

From the repo root: `python -m pytest tests/tools -q` (sample bundles: `sample_incidents/README.md`).

## Dependencies and licenses

| Library | Use | License |
|---|---|---|
| PyYAML | YAML parsing | MIT |
| pydantic | `ToolResult` model (src/schemas) | MIT |
| pytest | tests | MIT |

Everything else is Python standard library.