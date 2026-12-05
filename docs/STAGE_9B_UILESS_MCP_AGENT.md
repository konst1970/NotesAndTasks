# Stage 9B — Event-Driven UI-less AI Agent with MCP Integration

**Project:** NotesAndTasks  
**Repository:** https://github.com/konst1970/NotesAndTasks  
**Reference baseline:** `main`, commit `3af5ad52b1e7c033e860bdaa74bd521ebc7bc47b` (4 December 2026)  
**Position in roadmap:** after Stage 9, before Stage 10  
**Scope:** implement and deterministically verify the sixth interaction configuration.  
**Language:** English for all source code, tests, technical documentation and logs.

**Implementation baseline:** `main`, `26846cba314811c96cd69b8dacbbd87351cecfed` plus uncommitted local Stage 9B changes (5 December 2026). The reference baseline above is historical.

## 1. Objective

Implement **A6 — UI-less AI + MCP**, an explicitly enabled, event-driven AI agent that processes durable `note.created` events without a conversational session and invokes application tools through a real local Model Context Protocol (MCP) client/server connection.

Preserve the existing five configurations and the shared application core. The new configuration must be functionally equivalent to A5 for the same authorized operations, equivalent initial state, model responses and policy. The purpose is to complete the research platform's 2 × 2 comparison of AI initiation modes and integration mechanisms, not to expand the notes/tasks domain.

| ID | Configuration | Initiation | Integration | Authorization |
|---|---|---|---|---|
| A1 | CLI | Human | Direct API | Human-selected operations |
| A2 | GUI | Human | Direct API | Human-selected operations |
| A3 | Reactive Chatbot | Human request | Direct Tools | Human review of mutations |
| A4 | Reactive Chatbot + MCP | Human request | MCP | Human review of mutations |
| A5 | UI-less AI | Durable system event | Direct Tools | Explicitly enabled restricted policy |
| A6 | UI-less AI + MCP | Durable system event | MCP | Same restricted policy as A5 |

A3/A4 and A5/A6 compare integration mechanisms within a common initiation/authorization arrangement. A3/A5 and A4/A6 compare the reference reactive and event-driven arrangements; they also differ in authorization and interaction, so do not claim isolated causal effects of initiation without further controls. MCP is an integration protocol, not a UI or an autonomy level.

## 2. Mandatory collaboration and engineering rules

Read `AGENTS.md`, `README.md`, `docs/SRS.md`, `docs/TEST_SPEC.md`, `docs/plan.md`, `docs/AGENT.md` and `docs/MCP.md` in full before changing code. Inspect the current branch, working tree and current HEAD; the reference baseline above is not a command to reset or overwrite newer work.

- **ALWAYS follow TDD (Red → Green → Refactor) at EVERY implementation increment, including regression fixes, failure paths and integration behavior.** Write the tests first, run them, record the actual failure, implement the minimum change, rerun the tests and refactor without weakening assertions. If a test already passes, record this rather than manufacture a failure.
- **ALWAYS record and preserve persistent development and test logs at EVERY stage, EVERY TDD cycle and EVERY test run.** Use the existing logging conventions and append to `logs/development.log`; use unique files under `logs/tests/`. Record UTC timestamps, run IDs, revision, environment, requirement/test IDs, commands, actual outputs, exit codes, counts, durations, decisions and open issues. Do not truncate prior logs. Documentation-only changes require recorded pre/post verification rather than fabricated Red/Green tests.
- Do not introduce duplicated domain validation, alternate business rules or separate domain databases.
- Do not bypass tests, hard-code fixtures, weaken A5 safety guarantees or change unrelated functionality.
- Do not run formal research trials or claim empirical performance, usability, model accuracy or scientific novelty as part of Stage 9B.
- **Do not commit, push, create remote branches or otherwise modify the remote repository without separate explicit authorization.** Keep the work local. Do not publish local logs, databases, secrets or personal notes.
- Respect the existing protected specifications. The owner has approved the sixth configuration in principle. At the start, present a minimal proposed SRS/TEST_SPEC/plan amendment covering A6; apply those local specification edits only under the owner's explicit approval (the owner may approve the proposed amendments when handing off this task). Do not silently reinterpret the existing five configurations or unrelated requirements. If approval is pending, stop before production changes that conflict with the current SRS and report the exact proposed changes.

## 3. Existing code and the main architectural risk

Inspect these modules at the current HEAD:

| File | Existing role |
|---|---|
| `src/notesandtasks/agent.py` | A5 event loop, enablement, policy, transaction and recovery orchestration |
| `src/notesandtasks/agent_policy.py` | Evidence guard for source-supported task fields |
| `src/notesandtasks/events.py` | Persistent event and attempt state, event audit records |
| `src/notesandtasks/direct_tools.py` | Typed domain tool discovery, preparation and execution |
| `src/notesandtasks/chatbot.py` | Common conversational controller and provider/tool contract |
| `src/notesandtasks/mcp_host.py` | A4 human-initiated MCP host |
| `src/notesandtasks/mcp_tools.py` | Synchronous local stdio MCP client adapter, structured outcomes |
| `src/notesandtasks/mcp_server.py` | MCP server exposing shared domain tools |
| `src/notesandtasks/mcp_contract.py` | MCP wire contract and correlation metadata |
| `src/notesandtasks/providers.py` | Replaceable provider and local Ollama integration |

At the reference revision, `Agent._open()` constructs `EventStore`, `NotesService` and `TasksService` over the same SQLite connection. `Agent._process()` performs task effects and event completion in a single transaction. The MCP server instead opens separate service connections in a separate process. The existing MCP client reports `OUTCOME_UNKNOWN` when a call may have executed but its response is unavailable or invalid.

**Do not implement A6 by simply replacing `DirectTools` with `MCPTools` inside the current SQLite transaction.** The separate connection cannot participate in the same local transaction; the implementation could block on locks, commit partial effects or create duplicates after a lost reply.

## 4. Target architecture

```mermaid
flowchart TD
    H[Human request] --> C[Reactive controller]
    E[Durable note.created event] --> A[Event-driven controller]
    C --> D[Direct tool backend]
    C --> M[MCP client backend]
    A --> D
    A --> M
    M -->|Local stdio MCP / JSON-RPC| S[MCP server]
    D --> K[Common application services]
    S --> K
    K --> DB[(SQLite)]
```

Reuse the provider, common domain tool definitions, policy/evidence checks, normalized outcomes and event lifecycle semantics. Extract a minimal shared tool-backend interface (or use a documented structural protocol) for the existing `schemas()`, `is_mutating()`, `prepare()` and `execute()` operations where appropriate. Do not force transactional lifecycle methods into a generic tool contract when they belong to the event-processing boundary. Reuse/refactor the shared agent decision logic as needed; avoid copying the whole agent into a second implementation.

A6's model-driven domain reads and writes must traverse actual MCP transport. No fallback to direct domain calls in the A6 controller, no simulated MCP traffic, and no single MCP call that merely starts the existing direct-tool agent and disguises A5 as A6. The model remains on the controller side; the server owns authorized application execution. Event-control operations may have a dedicated MCP contract, but must not be presented to the LLM as freely callable application tools.

### 4.1 Preferred transaction and recovery design

Use a dedicated autonomous MCP server mode or separate agent MCP server entry point, reusing the existing application services and tool schemas. Preserve the existing conversational MCP server behavior and wire contracts for A4.

Preferred approach: **server-owned event transaction/session**, with an event claim recorded durably before starting the effect transaction. A possible lifecycle is:

1. The controller starts an enabled local MCP session, discovers domain tools and queries eligible events through a trusted event-control API.
2. The server acquires the existing per-database agent exclusion lock (compatible with A5), checks eligibility and attempt bounds, durably claims the event and issues an event/attempt-bound session identifier.
3. The server begins an event-scoped SQLite transaction using a common connection for event, note, task and application audit services. Reads must see prior authorized writes in the same event, when applicable.
4. The controller obtains the source note through MCP and uses the common provider/decision loop to select domain tools. All calls for the active event are routed through MCP, correlated to the event and attempt. The server validates the event identity, tool authorization and source evidence before any mutation.
5. The trusted controller requests completion after the model loop finishes successfully. The server persists task effects, successful audit records and `COMPLETED` status atomically, then returns the final outcome. Before commit, successful tool calls are provisional, not durable success.
6. On policy denial, invalid input, ambiguity, provider failure, interruption or timeout, abort/rollback the event effects and record the appropriate failure, skip or retry status using the existing semantics. Do not automatically retry an uncertain write or completion call.
7. If a response is lost, reconnect and inspect authoritative durable event state after the prior server session is definitively terminated or fenced. If `COMPLETED` is confirmed, do not replay; if effects were rolled back, use only the permitted remaining event-attempt budget. If reconciliation is impossible, report an explicit unknown outcome without claiming success or failure of committed effects.

Implement session isolation, single-worker exclusion, bounded lifecycle/cleanup, and rollback on EOF, cancellation or server death. Verify that stale or foreign event/attempt identifiers cannot authorize mutations. Do not hold a conflicting client-side SQLite write transaction while invoking the MCP server. Ensure no unreleased transaction or worker lock after shutdown.

Alternative implementation is acceptable only if documented before implementation and verified to preserve all existing guarantees, including atomic effects and completion (or an explicitly owner-approved equivalent transactional/idempotent recovery contract), bounded retries, accurate reporting and read-after-write semantics. Do not silently relax A5 behavior to accommodate MCP. A dedicated idempotent atomic batch may be considered if it preserves the required semantics and does not change the model-visible workflow without documenting the experimental confound.

### 4.2 Safety boundary

- Disabled by default. No provider calls, MCP subprocess, database opening or autonomous effects on a disabled invocation, matching the A5 reference behavior.
- No interactive input, confirmation prompt, GUI or external host required during processing. Explicit enablement is an operator configuration action, not a per-event user request.
- Same allowed operations as A5: reads and source-supported `create_task` linked to the triggering note. Deny deletions, note mutations, unrelated updates, unlinked/foreign-linked tasks, external actions and unknown tools.
- Enforce policy and evidence validation outside the LLM, at the trusted autonomous execution boundary; reuse existing policy logic. Do not trust annotations or client-supplied policy flags as authorization. The autonomous MCP session must not expose an unrestricted mutation bypass.
- Treat all note/tool-result text as untrusted data. Preserve the existing conservative evidence guard and defaults. Do not invent titles, due dates or priorities; handle material ambiguity as A5 does.
- Preserve dry-run semantics: no domain mutations, no live attempt consumption, no durable event-status transition; audit/preview metadata may be written as currently allowed. A later legitimate live run must remain possible.
- Use local stdio MCP only and the existing loopback Ollama provider restrictions. No TCP listener, cloud provider, credentials or model downloading introduced by A6.
- Keep raw note/task contents out of default persistent audit and protocol traces. Use configuration-specific identifiers (e.g. `AGENT_MCP`, proposed) consistently, with event ID, attempt, correlation, operation, decision and final outcome. Do not misattribute A6 activity as ordinary A4 traffic.

## 5. Operator interface

Preserve the existing A5 command unchanged. Suggested A6 entry point (the exact module name/CLI contract may be adjusted locally if justified and documented):

```bash
# A5 — existing direct agent
python -m notesandtasks.agent --db ./data/demo.sqlite3 --timezone Europe/Kyiv \
  --enable --model qwen2.5:3b --json

# A6 — disabled by default
python -m notesandtasks.mcp_agent --db ./data/demo.sqlite3 --timezone Europe/Kyiv --json

# A6 — preview only
python -m notesandtasks.mcp_agent --db ./data/demo.sqlite3 --timezone Europe/Kyiv \
  --enable --dry-run --model qwen2.5:3b --json

# A6 — live processing
python -m notesandtasks.mcp_agent --db ./data/demo.sqlite3 --timezone Europe/Kyiv \
  --enable --model qwen2.5:3b --json
```

Use an installed local tool-capable model; `qwen2.5:3b` is only an example. Use disposable databases for demonstrations; restore equivalent independent fixtures for comparisons rather than running A5 and A6 successively on already processed events. Match A5 flags for event selection, finite retries, max steps, provider timeout, JSON output, exit codes and error reporting; add a separate finite MCP timeout if needed. Keep the one-pass behavior (not a daemon). Preserve installation without MCP for core, CLI, GUI and A5.

## 6. Implementation sequence and mandatory tests

Use the existing tests as contracts, especially `test_agent*.py`, `test_mcp*.py`, `test_chatbot_equivalence.py` and shared fixture/oracle helpers. Extend existing parameterized tests where practical. The proposed traceability below reuses existing requirement/test IDs; add explicit A6 variants and new IDs only through the approved specification amendment.

| Increment | Required outcome | Traceability |
|---|---|---|
| 9B.0 | Baseline inspection and actual regression run; identify transaction and dependency constraints; propose/approve spec delta | AGENTS.md; SRS IR-04–IR-09, AR-01–AR-08 |
| 9B.1 | Minimal shared tool/event contract, preserved A3–A5 behavior | IR-06, EI-01, TC-I06, TC-COV |
| 9B.2 | Real autonomous MCP discovery and server-side authorized tool execution; no direct fallback | IR-04–IR-05, EI-04/EI-06, TC-I04/05, TC-A01–05 |
| 9B.3 | Event transaction lifecycle, crash recovery and unknown-outcome reconciliation | AR-05, DR-04, TC-A06/07 |
| 9B.4 | A6 controller, enablement, local provider, headless CLI, dry-run, retries and accurate reports | AR-01/06–08, TC-A08–12, TC-I09/10/11 |
| 9B.5 | Equivalent A5/A6 outcomes on independent fixtures; negative cases and full regression | IR-06–09, NFR-01–07, TC-I06–I08, TC-COV |
| 9B.6 | Documentation, traceability and Stage 9B completion report with evidence | NFR-08, AGENTS.md |

For **every** increment: Red → Green → Refactor, targeted tests, relevant regression and full accumulated regression at refactoring/acceptance checkpoints, with persistent logs. Keep actual MCP subprocess integration tests in addition to deterministic mock-provider unit tests. A mocked MCP adapter alone is not sufficient.

### 6.1 Required acceptance test matrix

| Test group | Minimum cases |
|---|---|
| Activation and transport | Disabled mode performs no provider/MCP/database work; actual MCP tool discovery and invocation with scripted provider; headless one-pass operation; protocol trace proves A6 uses MCP; A5 does not |
| Functional workflows | F3 creates exactly the three expected linked tasks; F4 follows the approved ambiguity convention; descriptive note creates no tasks; missing source note handled; correct defaults and independent SQLite state oracle |
| Policy | Allowed reads and linked task creation; reject unlinked or foreign-linked creation, deletes, updates, unknown tools, unsupported fields and prompt-injected instructions; test server-side rejection even when the client attempts to bypass its own policy |
| Contract coverage | All 24 current shared tool contracts (verify count at HEAD), corresponding to FR-01–FR-21, tested for applicable positive/negative cases; forbidden operations remain forbidden; compare normalized A5/A6 outcomes on restored fixtures |
| Atomicity | Inject failure after one or more task effects but before event completion/commit; verify no partial durable tasks, no false successful audit, and correct retry/skip state; verify read-after-write behavior within the transaction |
| Replay and recovery | Repeated delivery and restart after completion; client/server termination during an active event; lost tool response before completion; lost completion response after durable commit; malformed response; duplicate/stale session/attempt; concurrent A5/A6 workers; bounded retries; no duplicate or unsupported effects |
| Dry-run | Preview supported proposals without task changes, live attempt consumption or event-status changes; subsequent enabled live run succeeds once; no unrestricted mutation path |
| Provider and protocol faults | Unavailable/malformed provider response; unavailable MCP session; timeouts; policy/validation/audit/storage failure; unknown outcome is explicitly reported and resolved only by durable evidence |
| Audit and privacy | A6 config, event/attempt/correlation IDs, policy, proposed fields, outcomes and final status traceable; provisional vs committed operations distinguished; default logs omit raw sensitive text |
| Regression | Existing CLI, GUI, Chatbot, MCP Host, A5, service, persistence, event and provider suites; original command behavior and optional dependency isolation preserved |

Use scripted LLM outputs and independent fixtures/oracles for deterministic acceptance. Do not use LLM-generated prose as evidence. Fault tests must actually exercise the relevant process/transaction failure windows. If a live Ollama smoke test is feasible, label it separately as a smoke test, report real outcomes and do not treat it as a benchmark. No downloaded model or formal trial without the owner's approval.

## 7. Documentation and research preparation

After approval of the local spec amendment, update the relevant portions of `README.md`, `docs/SRS.md`, `docs/TEST_SPEC.md`, `docs/plan.md`, `AGENTS.md` and `docs/AGENT.md` / `docs/MCP.md` to describe six configurations, the Stage 9B scope, A6 usage and acceptance. Change only the relevant statements; preserve the existing restrictions, version history and original Stage 9 evidence. Do not rewrite the scientific chapter or create additional specification documents unless requested. Record the architecture decisions in the development log.

Update the experimental applicability matrix: A6 inherits the A5 applicability for SC-05, SC-06 and SC-08 unless an explicitly approved design change requires otherwise. With the current proposed 31 applicable pairs, this yields 34 pairs before repetitions; verify against the actual revised matrix. Keep non-applicable cases separate from failed trials. Stage 10 remains the cross-configuration acceptance gate; Stage 11 remains the experimental protocol/harness and formal trials gate.

For later research, make A6 observable under the same model and fixture conditions as A5. Record integration route, protocol call counts, errors, duration boundaries and model calls where available; retain missing measurements as missing, not zero. Do not introduce arbitrary performance thresholds or report hypothetical measurements as actual results. Record any necessary differences in transaction/control-message overhead as potential experimental confounds.

## 8. Definition of Done and final report

Stage 9B is complete only if A6 works through real MCP transport; the same restricted policy, independent state outcomes, transactional/replay safety, dry-run and recovery guarantees are verified; applicable deterministic tests and accumulated regression pass; documentation and traceability are aligned; and persistent evidence is present.

Return a concise completion report containing:

1. Starting/final working revision and working-tree state, approved specification changes, architecture decisions and files added/changed.
2. Exact launch commands for A5 and A6 and a disposable demonstration fixture.
3. Actual test commands, passed/failed/skipped/not-run counts, exit codes, durations and paths to persistent logs (including Red, Green and Refactor evidence).
4. Actual protocol and independent database evidence for positive, denied, rollback, lost-response and replay cases.
5. Outstanding defects, blocked checks, unverified live-model behavior, assumptions and deviations. Mark Stage 9B incomplete if any mandatory safety or acceptance check remains unresolved.
6. Confirmation that no commit, push or remote repository change was made without specific authorization.

**Do not proceed to Stage 10, Stage 11, the architecture-selection optimizer, or formal experimental data collection automatically. Stop after Stage 9B and report the evidence to the owner.**

## 9. Implementation and verification record

This section records implementation evidence separately from the original
assignment above. The owner approved the reviewed A6 amendment before 9B.1,
then authorized each subsequent increment. The amendment added IR-10, AR-09,
EI-08, TC-AM01–TC-AM10, A6 coverage/autonomous variants and three applicable
scenario pairs. Documentation completion changes no normative requirements,
test IDs, fixtures or expected results. The original Stage 9/A5 evidence is
preserved. HEAD remains the implementation baseline above; this is local work,
not a new committed release.

### 9.1 Implemented boundaries and files

| Area | Files under `src/notesandtasks/` | Verified behavior |
|---|---|---|
| Shared decisions/contracts | `tool_backend.py`, `agent_planner.py`, `agent_execution.py`; refactored `agent.py`, `chatbot.py`, `events.py` | A3–A6 share tool/provider contracts and applicable planning/execution logic; A5 remains direct. |
| Server event session | `agent_session.py`, `mcp_agent_contract.py`, `mcp_agent_server.py` | Dedicated local stdio endpoint, durable claim, event/attempt/token binding, independent policy/evidence checks, one connection for task/event/audit transaction, expiry/EOF rollback and bound final report. |
| Transport and controller | `mcp_agent_tools.py`, `mcp_agent.py` | Actual SDK discovery/calls, no client-side domain executor/fallback, one-pass CLI, bounded lifecycle, unknown-outcome fencing/reconciliation and disabled dependency isolation. |
| Independent verification | `tests/test_tool_backend.py`, `tests/test_agent_planner.py`, `tests/test_agent_execution.py`, `tests/test_agent_session*.py`, `tests/test_mcp_agent*.py`, `tests/test_agent_comparison_oracle.py`, supporting `tests/agent_comparison.py` and fault/crash/network peers | Exact domain facts, all 24 contracts with denials, real transport and process-failure windows, audit/privacy, replay, reusable preview and independent A5/A6 fixture comparisons. |
| Test oracle correction | `tests/test_cli_equivalence.py` | Stable full-row ordering after generated-ID normalization; tested to retain sensitivity to incorrect fields and multiplicity. No production change was needed in 9B.5. |
| Operator/evidence documentation | `README.md`, `AGENTS.md`, `docs/AGENT.md`, `docs/MCP.md`, `docs/SRS.md`, `docs/TEST_SPEC.md`, `docs/plan.md`, this file | Actual A6 usage, status, traceability and evidence; original requirements/rules/history retained. The LaTeX/PDF scientific report is unchanged. |

Model-driven domain operations cross MCP individually. The server exposes the
24 existing domain contracts, not a disguised call to run A5. Trusted lifecycle
controls are outside the model inventory; the planner additionally supplies
`request_clarification`. Allowed source-linked task calls are provisional until
their effects, successful audits and COMPLETED state commit together. Rejection
or interruption rolls back the event transaction. A6 uses the same canonical
`.agent.lock` as A5, acquired by the dedicated server before opening storage.

An unavailable/invalid reply never authorizes automatic call replay. A fresh
server must fence the prior worker before reading durable state. Confirmed
COMPLETED is returned without repeating effects; a confirmed rolled-back claim
retains its persistent attempt count. Unavailable authoritative evidence remains
OUTCOME_UNKNOWN. A6 stops the current pass after uncertainty; unconfirmed
shutdown permanently prevents reuse of that controller instance.

### 9.2 Operator commands and evidence interpretation

The actual [A6 guide](MCP.md#a6-event-driven-ui-less-ai-with-mcp) documents every
flag, default, status and exit code. The [disposable walkthrough](MCP.md#disposable-a6-walkthrough)
creates F3 through the CLI before preview, live processing and replay. With an
installed environment and model, the corresponding agent commands are:

```bash
# Substitute a disposable seeded database and an installed local model.
demo_db='/path/to/disposable/demo.sqlite3'
model_name='MODEL_NAME'
# A5: direct tools, one enabled pass
python -m notesandtasks.agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --model "$model_name" --json
# A6: disabled, no storage/provider/MCP work
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv --json
# A6: reusable preview
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --dry-run --model "$model_name" --json
# A6: live pass; use its own initial fixture for comparison with A5
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --model "$model_name" --json
```

Do not run the enabled A5 and A6 comparison commands successively against one
already-processed queue. Restore separate equivalent initial fixtures first.
The normal JSON result is `{status, events}`, not the domain CLI's `{ok,
result}` envelope. An event reports its actual status, event/correlation IDs,
attempt count, results, error and preview proposal. If begin metadata cannot be
confirmed, attempt/correlation can be null; missing evidence is not zero.

Defaults are 2 durable live attempts, 8 provider rounds, 60-second provider
requests, 10-second MCP requests and a 300-second server idle event deadline.
Retries happen only on a later invocation within the same budget. Dry-run
consumes no live attempt or domain/event-status mutation and remains eligible
for later live execution. Errors and unknown outcomes return exit 1, bad
configuration returns 2, and disabled/idle/success returns 0. Startup failures
can use sanitized stderr even with `--json`.

Runtime configuration is `AGENT_MCP`, distinct from A5 `AGENT` and A4 `MCP`.
The default protocol trace is `<database basename>.agent-mcp.chat.jsonl`.
SQLite application/event audits and metadata traces retain event, attempt,
correlation, policy and outcome information without raw note/task text or
session tokens. Console results/proposals can contain requested application
data. Development output below uses synthetic fixtures only.

### 9.3 Incremental TDD and regression evidence

All paths in this section refer to retained local, Git-ignored evidence.
Fresh clones do not include these files. `logs/development.log` is the
append-only chronological index; per-run `-completion.json` files identify
every targeted/regression log, actual failure, correction and changed-file hash.
Passing mock-provider checks establish software behavior under those inputs,
not actual model accuracy.

| Increment and run ID | Actual Red / Green / Refactor record | Final accumulated suite |
|---|---|---|
| 9B.0 `20261204T203326Z-stage9b0-b51b4fcf` | Read-only inspection, actual baseline and proposed amendment; literal production Red/Green N/A. Approved delta retained as `-spec-amendment-v2.patch` / `.json`. | 1049 passed, no failures/errors/skips; exit 0. |
| 9B.1 `20261204T204253Z-stage9b1-4ff9e27f` | Backend: Red 3 failures → Green 81 selected passes → Refactor 1052 passes. Planner: Red 23 failures → Green 23 targeted + 198 existing passes → final regression. | 1075 passed; exit 0; 137.95 s. |
| 9B.2 `20261204T210426Z-stage9b2-8c6bf555` | Four cycles: executor Red 3; server Red 33 plus a later annotation regression; client Red 13 with two intermediate defects; expiry/boundaries Red 7 with 53 already passing. Corrections and targeted Green runs retained; no manufactured failures for passing cases. | 1139 passed, 1 warning; exit 0; 171.00 s. |
| 9B.3 `20261205T055038Z-stage9b3-85bc3907` | Reconciliation Red 19 plus a later audit regression → Green 20 / 81 relevant passes. Process/storage faults: corrected Red 4 behavior failures / 12 already passing after two fixture corrections → Green 16 / 97 relevant passes → final regression. | 1175 passed, 2 warnings; exit 0; 239.10 s. |
| 9B.4 `20261205T134111Z-stage9b4-3e458698` | Four cycles: Red 5 final-report failures → Green 28; Red 35 controller failures → Green 35 + 51 existing; CLI Red 25 / 1 already passing → Green 26 + 37 existing after FD-capture fixture correction; shutdown Red 2 / 4 already passing → Green 92 relevant cases. Intermediate full suites retained. | 1247 passed, 2 warnings; exit 0; 293.80 s. |
| 9B.5 `20261205T142116Z-stage9b5-ed53e60d` | 48 new contract checks already passed. Four paired-workflow failures exposed UUID-dependent test ordering: dedicated oracle Red 1 failure / 8 passes → one-line comparator fix → Green 123 → 1328-test regression. Isolation fixture correction restored only required Tk under Python `-S`; 18 isolation/network checks passed. Production unchanged. | 1346 passed, 3 warnings; exit 0; 379.63 s. |
| 9B.6 `20261205T170741Z-stage9b6-11b2bc99` | Documentation-only; AGENTS §4 permits logged pre/post checks. Precheck found 7 stale status statements (exit 1); postcheck, actual synthetic command verification and final regression are retained under this run ID. No artificial Red/Green or production/test changes. | See final verification outcome below. |

The [executed test index](TEST_SPEC.md#12-executed-stage-9b-verification) maps
IR-10 / AR-09 / EI-08, TC-AM01–10, A6 TC-A01–12 and applicable TC-I05–11 /
TC-COV-AGENT_MCP-01–21 / TC-Q families to actual files. The 9B.5 `-coverage.json`
lists all 99 newly executed parameter cases, separately from the planned test
families. No failures/errors/skips remain in the accepted 9B.1–9B.5 final suites.

Retained independently checked artifact manifests:

- `logs/20261204T210426Z-stage9b2-8c6bf555-protocol-evidence.json`: actual positive/denied/rollback protocol behavior.
- `logs/20261205T055038Z-stage9b3-85bc3907-recovery-evidence.json`: actual crash/response-loss/fencing and independent durable state.
- `logs/20261205T134111Z-stage9b4-3e458698-operator-evidence.json`: headless CLI, preview/live/replay, final-report and unknown-outcome artifacts.
- `logs/20261205T142116Z-stage9b5-ed53e60d-equivalence-evidence.json`: independent A5/A6 fixtures, SQL counts/fields, audit/protocol records and base-wheel hashes.
- `logs/20261205T170741Z-stage9b6-11b2bc99-completion.json`: final documentation/command/regression results and overall Stage 9B decision, created only after verification passes.

The 9B.6 checks preserve all source/test/packaging and scientific-report bytes,
the original SRS requirement rows, test expectations, revision history and all
AGENTS rules. Every documentation link, code-fence boundary and the 34-pair
applicability matrices is checked. Documented agent commands are executed with
a local HTTP provider double and real MCP on a disposable F3 database, including
disabled mode, preview, live processing and replay; no live model is involved.

### 9.4 Limits and next gate

Known intermittent Tkinter `Variable.__del__` main-thread cleanup warnings
remain visible in full-suite logs. They predate A6; they were not suppressed or
treated as failed assertions. The verification environment uses Python 3.13.5,
SQLite 3.46.1, pytest 9.2.0, MCP 2.3.0, anyio 4.16.0, jsonschema 4.26.0,
pydantic 2.14.4 and a real Xvfb display with Tk 8.6. Other supported Python
versions are not established by this single-environment run.

A5/A6 share authorized domain outcomes and policy, not every internal failure
representation: A5 completion-storage failure can retain a RUNNING durable
claim, whereas A6 can report recorded rollback/retry. Both must leave zero
partial effects/success audits and preserve attempts. MCP-specific lost-reply
conditions are separately tested, not invented for A5. The shared evidence guard
is conservative literal validation and cannot establish general semantic
actionability. Legacy direct/MCP tool-description wording and control-message /
transaction overhead remain potential research confounds.

**Not run in Stage 9B:** live-model accuracy evaluation, formal TC-I12/13 or
research TC-E trials, human usability/timing studies, benchmark analysis or
scientific-chapter revision. No models were downloaded and no personal database
was used. The 34 applicable scenario/configuration pairs are a plan, not
completed experiments. NFR-08 documentation here does not satisfy future formal
trial reproducibility by itself.

The proposed next step is Stage 10: complete the six-configuration acceptance
matrix and quality/architecture audit, adding failing regressions for any gap
and retaining independent state evidence and full regression logs. Owner
authorization is required to begin it. Stage 11 harness/protocol/trials remain
separate; formal collection requires an approved experimental protocol. No
staging, commit, push or remote repository action is authorized by Stage 9B.

### 9.5 Final verification outcome — 5 December 2026

The final accumulated regression completed with **1346 passed, 0 failed,
0 errors, 0 skipped, 3 warnings, exit 0, 424.85 seconds**. All GUI acceptance
cases used real Tk/Xvfb. The warnings are the retained intermittent Tkinter
destructor warnings described above. The local command actually executed was:

```bash
.venv/bin/python logs/tools/stage9b6.py VERIFY final-regression \
  .venv/bin/python logs/tools/with-display.py \
  env PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  NOTESANDTASKS_TEST_WHEEL=logs/builds/20261205T142116Z-stage9b5-ed53e60d/notesandtasks-0.1.0-py3-none-any.whl \
  .venv/bin/python -m pytest -q \
  --junitxml=logs/tests/20261205T170741Z-stage9b6-11b2bc99-final.xml
```

The logging/display helpers and unchanged offline base wheel are local ignored
verification artifacts; they are not prerequisites supplied by a fresh clone.
The ordinary installed command remains `python -m pytest -q`, with a display
required for full GUI acceptance.

Actual final output is retained in
`logs/tests/20261205T170741Z-stage9b6-11b2bc99-final-regression-20d8c133.log`,
with the JUnit file named above. Documentation checks passed for original
requirement/test/rule preservation, source/test/report byte integrity, 58 local
links/anchors, all code-fence boundaries and both 34-pair applicability matrices.
The synthetic command run passed preview/live/replay and independent A5 state
comparison; its commands, outputs, database facts and protocol hashes are in
`logs/20261205T170741Z-stage9b6-11b2bc99-operator-evidence.json` and
`logs/tests/20261205T170741Z-stage9b6-11b2bc99-documented-commands-final-b14a72b2.log`.
Earlier failed documentation/helper/whitespace checks remain in separate logs
with their actual exit statuses and corrections. They were not application
regression failures. Literal Red/Green for 9B.6 is N/A under the documented
documentation-only exception; earlier production TDD cycles remain preserved.

Stage 9B's assigned deterministic implementation and documentation gate is
complete; no required check in this scope remains blocked, failed or skipped.
The completion manifest records final evidence hashes and the append-only END
records. The stage began on a clean `main` at
`26846cba314811c96cd69b8dacbbd87351cecfed`; HEAD is unchanged. There are 42
changed/new project files from Stage 9B in the working tree, none staged.
Only the eight existing documentation files changed during 9B.6; all production
and test bytes match the accepted 9B.5 baseline. No Git add, commit, push or
remote repository change occurred. Work stops here for owner review. Stage 10
and the unexecuted research checks listed above require their separate gates.
