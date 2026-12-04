# MCP-based AI

This configuration uses a human-initiated terminal host, the replaceable Ollama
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
