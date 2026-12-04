# Stage 9B — Event-Driven UI-less AI Agent with MCP Integration

**Project:** NotesAndTasks  
**Repository:** https://github.com/konst1970/NotesAndTasks  
**Reference baseline:** `main`, commit `3af5ad52b1e7c033e860bdaa74bd521ebc7bc47b` (4 December 2026)  
**Position in roadmap:** after Stage 9, before Stage 10  
**Scope:** implement and deterministically verify the sixth interaction configuration.  
**Language:** English for all source code, tests, technical documentation and logs.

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
