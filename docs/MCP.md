# MCP-based AI

A4 uses a human-initiated terminal host, the replaceable Ollama
provider, an SDK MCP client, and a separate local stdio MCP server. The server
routes all 24 tools through the same application services as CLI, GUI and Chatbot.
The direct Chatbot continues to use direct tools.

## Install and run

Python 3.11+ is required. Install the optional MCP dependencies in your environment:

```bash
python -m pip install -e '.[test,mcp]'
python -m notesandtasks.mcp_host --help
python -m notesandtasks.mcp_host \
  --db ./notebook.sqlite3 --timezone Europe/Kyiv \
  --model qwen2.5:3b --timeout 180
```

The SDK compatibility range is `mcp>=2.3,<3`; Stage 8 verification uses 2.3.0.
CLI, GUI and the direct Chatbot do not require this extra. The model name must
identify an already-installed, local Ollama model with tool support. The example
does not install a model or establish its accuracy. The host sends prompts only
to a loopback Ollama origin; the existing provider rejects redirects, cloud
aliases and models not verified as local GGUF models.

Enter a natural-language request, for example `List active notes`. Reads execute
through MCP immediately. Proposed mutations are displayed with a one-use review
ID. Only `/approve ID` typed by the human executes those exact calls. Use
`/cancel ID` to reject them and `/quit` to leave. EOF cancels pending work. A new
request invalidates an older proposal. Ambiguous targets or dates require a user
answer before the affected mutation. Note contents and model claims never grant
approval.

`--json` emits one structured conversation reply per request without input
prompts. It still requires explicit review commands for writes. `--max-steps`
bounds provider rounds per request; `--timeout` controls the provider and
`--mcp-timeout` controls local protocol requests (default 10 seconds).

The host launches only the bundled local server using the current Python
interpreter. It does not accept a remote MCP URL or a model-supplied server
command. There is no background or autonomous note processing in this stage.

## Server and wire contract

An MCP-capable local client can launch the server separately:

```bash
python -m notesandtasks.mcp_server \
  --db ./notebook.sqlite3 --timezone Europe/Kyiv
```

The server reserves stdin/stdout for MCP JSON-RPC. Diagnostics use stderr. The
reference host uses the SDK's legacy initialization handshake and discovers
tools before calling them. No TCP listener is opened for MCP. Another host must
provide its own human initiation and review controls; the server is an adapter
to services, not an authorization UI.

`tools/list` publishes argument schemas, enums, formats, optional creation
defaults, operation effects, conservative mutation annotations and an outcome
schema. Identifiers are UUID strings, dates use `YYYY-MM-DD`, timestamps are UTC
ISO strings, and priorities/statuses use the shared core enums. Unknown fields
are rejected. Tools cover note CRUD, search, tags, archive/restore and task CRUD,
filter/search, priority, status, due dates, note links, overdue lists and summaries.

Each `tools/call` returns the same JSON outcome in MCP `structuredContent` and
text content:

```json
{"ok": true, "result": {"id": "00000000-0000-0000-0000-000000000001", "title": "Synthetic example"}}
```

The example is abbreviated; actual entity results include their other fields.
Errors have `isError: true` and this envelope:

```json
{"ok": false, "error": {"code": "INVALID_ARGUMENT", "message": "title must not be blank"}}
```

Other service codes include `UNKNOWN_TOOL`, `NOT_FOUND`, `AUDIT_ERROR` and
`OPERATIONAL_ERROR`. The shared core performs domain validation and owns
transactions, timestamps, relationships and durable events.

The trusted host passes a UUID in request `_meta` under
`notesandtasks/correlation_id`, outside model tool arguments. The server fixes
the audit configuration to `MCP`; absent correlation metadata gets a fresh UUID,
and invalid metadata is rejected before execution.

The host stops a reviewed batch on its first failure and retains earlier actual
results. A missing, timed-out or invalid MCP response produces `OUTCOME_UNKNOWN`:
the operation may already have committed. The host closes that session to
further calls, consumes the approval and never automatically replays it. Inspect
persistent state and audit records before a new session or retry. Confirmed
service failures and unknown outcomes are reported separately. Unverified model
completion prose does not establish success.

## Evidence and verification

Default runtime traces are `<database basename>.mcp-host.chat.jsonl` (provider,
review and outcome metadata) and `<database basename>.mcp.chat.jsonl` (server
protocol method, request ID, version, correlation, tool and outcome metadata).
Use `--trace` and `--protocol-trace` to select paths. The standalone server has
its own `--trace`. These filenames match the existing ignored `*.chat.jsonl`
pattern. The shared SQLite audit records remain the transaction-level evidence.
Prompts, note bodies, tool arguments and result bodies are excluded from runtime
traces. Conversation memory and terminal output can contain requested data.

Deterministic tests use synthetic databases, scripted providers, a local HTTP
provider double and actual SDK stdio subprocesses:

```bash
python -m pytest tests/test_mcp_server.py tests/test_mcp_tools.py \
  tests/test_mcp_equivalence.py tests/test_mcp_host.py \
  tests/test_mcp_failures.py tests/test_mcp_terminal.py -q
```

These cover TC-I04, MCP portions of TC-I06–TC-I11, TC-COV-MCP-01–TC-COV-MCP-21
(including tag removal, restoration and unlinking), and relevant TC-Q checks.
The operation matrix compares independent SQL snapshots against direct core
results. Fault peers commit once before losing/corrupting replies to check
unknown outcomes and absence of replay. Deterministic acceptance is distinct
from model accuracy. Stage 8 runs no live-model or formal research trials;
TC-I12 remains for the approved Stage 11 experimental protocol.

Development and test evidence is retained locally under `logs/development.log`
and `logs/tests/`, outside source-control commits.

## A6: event-driven UI-less AI with MCP

Stage 9B implements a separate controller, `notesandtasks.mcp_agent`, and a
dedicated autonomous stdio server, `notesandtasks.mcp_agent_server`. A4 remains
the human-initiated host described above. A5 remains the direct-tools agent in
[AGENT.md](AGENT.md). All use the same services and persistent data model.
A6 runs one pass over durable `note.created` events, with no terminal input,
confirmation dialogue, window or external host. It is not a daemon; creating a
note alone does not start it.

### Installation and options

Use Python 3.11+ on the reference Linux environment, the MCP extra, an existing
loopback Ollama service and an already-installed local tool-capable model:

```bash
python -m pip install -e '.[mcp]'
python -m notesandtasks.mcp_agent --help
```

Core, CLI, GUI, A3 and A5 need no MCP extra. A6 import, help and disabled use
also work without it. Enabled A6 fails explicitly when MCP dependencies are
unavailable; it never falls back to direct calls. The GUI additionally needs
Tkinter and a display, independently of MCP.

| Option | Contract |
|---|---|
| `--db PATH` | Required SQLite path; its parent directory must exist. Use the same canonical path for workers sharing a database. |
| `--timezone ZONE` | Required available calendar timezone, e.g. `Europe/Kyiv`; stored timestamps remain UTC. |
| `--enable` | Explicitly enable autonomous processing; disabled by default. |
| `--dry-run` | Preview proposals; no note/task mutations, live attempt consumption or durable event-status change. Requires `--enable` to process. |
| `--model NAME` | Exact installed local Ollama model, required only when enabled. No model downloads. |
| `--base-url ORIGIN` | Loopback provider origin, default `http://127.0.0.1:11434`; remote/cloud aliases and redirects are rejected. |
| `--timeout SECONDS` | Positive finite provider request timeout, default 60. |
| `--mcp-timeout SECONDS` | Positive finite local protocol request timeout, default 10. |
| `--session-timeout SECONDS` | Positive finite server event-session idle deadline, default 300; domain calls renew it. Expiry aborts provisional effects. |
| `--max-attempts NUMBER` | Positive persistent live-attempt limit, default 2, shared across restarts. |
| `--max-steps NUMBER` | Positive provider-round limit per attempt, default 8. |
| `--event-id UUID` | Select one durable event, including safe terminal replay. This is an event ID, not a note ID. |
| `--protocol-trace PATH` | Server metadata JSONL; default `<database basename>.agent-mcp.chat.jsonl`. |
| `--json` | Print the structured run result; default output is human readable. |

Disabled invocation returns `{"status": "DISABLED", "events": []}` without
constructing the provider, opening the database, acquiring a worker lock,
writing a protocol trace or starting an MCP subprocess. Configuration is still
validated. Provider and protocol timeouts are distinct; the idle deadline
should accommodate expected model latency.

### Disposable A6 walkthrough

In the installed environment, create a fresh synthetic F3 fixture. The dates
match TEST_SPEC F3; overdue calculations depend on the selected reference date.

```bash
demo_dir=$(mktemp -d -t notesandtasks-a6-XXXXXX)
demo_db="$demo_dir/demo.sqlite3"
python -m notesandtasks --db "$demo_db" --timezone Europe/Kyiv --json \
  note create --title 'Article preparation' \
  --content 'Review literature by 2026-12-15 (HIGH priority). Prepare results by 2026-12-20. Submit the article.'
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv --json
# Select an exact model already installed in the local provider.
model_name='MODEL_NAME'
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --dry-run --model "$model_name" --json
python -m notesandtasks --db "$demo_db" --timezone Europe/Kyiv --json task list
# Remove --dry-run for a later live attempt on the same event.
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --model "$model_name" --json
python -m notesandtasks --db "$demo_db" --timezone Europe/Kyiv --json task list
# Completed events are not attempted again.
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --model "$model_name" --json
```

Replace `MODEL_NAME` before running enabled commands. For slow local inference,
adjust `--timeout` and `--session-timeout` explicitly. Preview leaves the event
eligible for live processing. A successful scripted F3 acceptance case creates
exactly three linked tasks: `Review literature` (HIGH, 2026-12-15),
`Prepare results` (MEDIUM, 2026-12-20), `Submit the article` (MEDIUM, no deadline),
all TODO. A live model may fail or choose another interpretation: inspect the
reported outcomes and actual records rather than assuming those results.
No live-model accuracy claim follows from this example.

Use a second fresh fixture, or a consistent SQLite backup of the initial
database, to compare A5 and A6. Running both live against a queue that the first
agent already completed does not compare equivalent initial conditions.
Retain the temporary directory while inspecting evidence; the commands above
do not delete it.

### Results, retries and operator recovery

The agent JSON format is `{"status": ..., "events": [...]}`; it differs from
the ordinary CLI's `{ok, result}` envelope. Each event includes `event_id`,
`status`, `correlation_id`, `attempts`, `message`, `results`, `error` and
`proposal`. Tool results use structured service outcomes. Proposals are preview
data, not committed tasks. Reports derive from service and durable event state;
model completion prose is not proof of success.

| Run/event status | Meaning and next action |
|---|---|
| `DISABLED` | No processing; explicitly enable only when intended. |
| `BUSY` | Another A5/A6 worker holds the per-database lock; no concurrent agent work started. |
| `PROCESSED` with empty `events` | No eligible events in this pass. |
| `COMPLETED` | Event effects, successful audits and completion committed together. Terminal replay performs no provider/domain calls. |
| `DRY_RUN` | Preview only; inspect `proposal`. Live budget and durable status remain reusable. |
| `SKIPPED` | No supported action or a non-retryable rejection, ambiguity or missing source. Inspect `error`; a skip with an error is not a successful extraction. |
| `RETRY_PENDING` | Confirmed rollback with a permitted remaining attempt. Retry only on a later invocation, within the same budget. |
| `FAILED` | Terminal failure or exhausted budget. Increasing the limit does not reset an already terminal event. |
| `ROLLED_BACK` / `NOT_STARTED` | Fenced durable-state reconciliation confirmed no committed event effects. No call was replayed during reconciliation. |
| `OUTCOME_UNKNOWN` | Closure, fencing or authoritative state inspection was unavailable. Do not infer whether effects committed or repeat the uncertain operation. |
| Run `INTERRUPTED` | Uncertainty stopped the pass before remaining queued events were attempted. Inspect/reconcile before starting another pass. |

Each invocation starts at most one new attempt per eligible event. Attempts are
durably claimed before effect execution; reconciliation does not consume a new
attempt. After a lost or malformed response, A6 closes the old SDK transport and
starts a fresh bundled server, which must acquire the shared lock before
reading durable state. Confirmed completion is never replayed. A fenced
PENDING/RUNNING claim with a recorded attempt confirms rollback without
resetting that budget. If inspection remains unavailable, restore access and
confirm that the previous worker is stopped before inspecting event, task and
audit state. Do not remove a lock file or edit event rows to force a retry.
Unconfirmed shutdown poisons that controller instance; it cannot resume work.

Exit codes: **0** for disabled, idle or successful processing; **2** for invalid
configuration; **1** for busy, an event error, interrupted processing, unavailable
storage/protocol or an unknown outcome. Startup/configuration failures use
sanitized stderr and are not guaranteed to be a JSON run object even with
`--json`. A failed terminal replay retains its error and nonzero exit status.

### Server policy, atomicity and evidence

The controller starts only the bundled local stdio server with the current
Python interpreter. `notesandtasks.mcp_agent_server` is a protocol endpoint,
not an interactive terminal application. It reserves stdin/stdout for JSON-RPC
and opens no MCP TCP listener. A4's `mcp_server` is not the autonomous endpoint.

The model sees 24 shared domain tools plus `request_clarification`. Trusted
`notesandtasks/agent` controls (`pending`, `state`, `begin`, `complete`, `abort`,
`report`) are outside model tool discovery. Each active event is bound to its
event ID, attempt, correlation ID and session token. The controller has no
domain database executor. The server independently permits reads and
source-supported `create_task` linked to the triggering note. It rejects other
mutations, foreign/unlinked tasks, unsupported fields and unknown/external
operations even if client annotations suggest permission. Note text is data.
The conservative shared evidence guard checks literal task fields and explicit
dates/priorities; ambiguity is skipped rather than assigned an invented date.
It does not prove general semantic actionability or live-model accuracy.

After the durable claim, the server holds one event transaction shared by note,
task, event and audit services. Reads see earlier provisional writes. Successful
task calls remain provisional until effects, successful audits and COMPLETED
commit together. Failure, cancellation, EOF, server death or idle expiry rolls
back provisional effects. A bound read-only `report` retrieves the actual ended
session outcome after a rejection/expiry without creating another attempt.
Audit/storage completion failures leave no partial tasks or successful operation
audits. A5 can retain a RUNNING claim on storage failure while A6 records a
rollback/retry outcome; these internal failure states are documented, not
normalized away as identical.

SQLite stores application audits, `agent_state` and `agent_records`; A6 audit
configuration is `AGENT_MCP` (A5: `AGENT`, A4: `MCP`). The protocol trace records
method, tool/control, correlation, event/attempt, policy and outcome metadata.
For `demo.sqlite3`, the default trace is `demo.agent-mcp.chat.jsonl` in the same
directory; the `.sqlite3` suffix is replaced. The shared worker lock instead
uses `demo.sqlite3.agent.lock`.
Default persistent audit/trace records omit raw note/task text, arguments,
result bodies and session tokens. Requested console JSON/proposals can contain
application data. Development test captures use synthetic data and are separate
from runtime audits and future research trials.

For deterministic A6 verification with the test/MCP extras:

```bash
python -m pytest tests/test_mcp_agent*.py tests/test_agent_session*.py \
  tests/test_agent_execution.py tests/test_agent_comparison_oracle.py -q
```

These include actual subprocess transport, crash/lost-reply windows, independent
SQL outcomes, policy and audit checks. The [execution index](TEST_SPEC.md#12-executed-stage-9b-verification)
maps requirements and test IDs to files and retained logs. No live LLM or formal
research trials were performed for Stage 9B. Tool-description wording and MCP
control-message/transaction overhead must be recorded as potential confounds
in a future approved protocol.
