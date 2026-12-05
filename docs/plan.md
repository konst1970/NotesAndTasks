# NotesAndTasks — Implementation Plan

| Field | Value |
|---|---|
| Version | 0.2 |
| Date | 2026-12-04 |
| Status | Implementation through Stage 9B; Stage 10/11 gates pending (status note 2026-12-05) |
| Repository | `konst1970/NotesAndTasks` |
| Requirements baseline | SRS v0.2 |
| Verification baseline | TEST_SPEC v0.2 |
| Intended location | `docs/plan.md` |

## 1. Purpose and governing documents

This plan translates the existing requirements and test specification into an incremental implementation sequence for Codex. NotesAndTasks is a compact local-first notebook and task manager and a research testbed for comparing six interaction configurations, with A6 added in Stage 9B. The shared domain implementation must remain the same across configurations.

Read the following files in full before beginning work:

- [AGENTS.md](../AGENTS.md): mandatory collaboration, TDD and logging rules.
- [README.md](../README.md): project scope and research motivation.
- [SRS.md](SRS.md): authoritative requirements.
- [TEST_SPEC.md](TEST_SPEC.md): test cases, fixtures, expected results and acceptance rules.
- This plan: implementation sequence, dependencies, work packages and completion gates.

This plan does not supersede the SRS, amend test conventions, authorize new features or replace an approved experimental protocol. If a discrepancy is discovered, report it and obtain the owner's decision before changing the affected requirement or test. No separate SDD is required. Do not create additional specifications unless requested.

## 2. Mandatory workflow for every stage

**Every implementation increment must follow TDD (Red → Green → Refactor). Every stage and every test run must produce persistent logs. No commit or push is permitted without explicit authorization.**

### 2.1 Entry checklist

- [ ] Inspect the current branch, revision, working tree and existing user changes.
- [ ] Read the governing documents and the relevant test cases in full.
- [ ] Identify the assigned stage, requirements, dependencies and acceptance gate.
- [ ] Check that prerequisites are met and that open decisions affecting this stage have been resolved.
- [ ] Create or append a START entry in `logs/development.log` with a unique run ID, UTC time, environment, scope and requirement/test IDs.
- [ ] Report pre-existing failures or incomplete prerequisites without concealing or overwriting them.

### 2.2 TDD cycle

Apply the following cycle to each behavior, not merely once to an entire stage:

1. **Red:** write a test first; run it; confirm that it fails for the intended reason; preserve the actual output and exit code. If the test already passes, investigate and log the existing behavior rather than manufacturing a failure.
2. **Green:** implement the minimum production behavior needed; rerun the same test; run the relevant existing regression tests; preserve actual output and exit codes.
3. **Refactor:** improve the implementation without changing verified behavior; rerun targeted and accumulated deterministic tests; log the changes and outcomes. If no refactoring is justified, explicitly record that decision.
4. Repeat for boundary conditions, negative cases, integration behavior and bug fixes.

Configuration and documentation-only work may not admit a literal failing behavioral test. In such cases, record the reason and perform meaningful pre/post verification where possible. This is not permission to bypass TDD for production behavior. Do not weaken assertions, remove inconvenient tests or hard-code outputs for a fixture.

### 2.3 Mandatory logs

Use the layout already proposed in AGENTS.md:

```text
logs/
├── development.log
├── tests/
│   └── <run-id>.log
└── experiments/
    └── <run-id>.jsonl
```

`development.log` is append-only. Record stage START/END, Red/Green/Refactor, commands, test IDs, changed files, decisions, errors, exit codes, durations and paths to detailed evidence. Every test invocation, including a failed or interrupted run, receives a separate persistent log. Never overwrite a previous run.

Example Bash invocation once pytest exists (illustrative, not an executed test):

```bash
mkdir -p logs/tests
run_id="$(date -u +%Y%m%dT%H%M%S)-$(python -c 'import uuid; print(uuid.uuid4().hex[:8])')"
set -o pipefail
python -m pytest -q 2>&1 | tee "logs/tests/${run_id}.log"
statuses=("${PIPESTATUS[@]}")
printf 'pytest_exit=%s tee_exit=%s\n' "${statuses[0]}" "${statuses[1]}" | tee -a "logs/tests/${run_id}.log"
```

Record both statuses in the development log. If output capture fails, report the blocker; do not claim completion. Adapt commands to the actual environment and test selection. Do not log credentials, secrets or private note contents by default. Record observable evidence, not hidden model reasoning.

Keep local generated logs and databases out of normal commits. Preserve logs across sessions. Do not stage or publish them without authorization. Runtime application audit records (NFR-06, AR-06) and research trial records (ER-06) are separate from development logs and must also be implemented and verified.

### 2.4 Exit checklist and approval gate

- [ ] All assigned applicable mandatory tests pass, except explicitly deferred dependencies recorded as incomplete.
- [ ] Accumulated deterministic regression suite passes; report pre-existing failures separately if any.
- [ ] Required inspections are satisfied and all actual logs exist.
- [ ] Report requirement/test IDs, test counts, exit codes, changed files, log paths and remaining issues.
- [ ] Append an END record with PASS, FAIL, BLOCKED or incomplete status, supported by evidence.
- [ ] Inspect the final working-tree diff; preserve user changes.
- [ ] Stop at the stage boundary for owner review before beginning the next stage, unless the owner explicitly authorizes a larger batch.

A partial stage may be reported but not declared complete. BLOCKED, NOT RUN and genuinely non-applicable N/A are distinct outcomes. The owner decides whether to proceed despite a blocker; mandatory acceptance criteria remain unchanged.

## 3. Implementation sequence

| Stage | Work package | Dependencies | Primary completion evidence | Current status (2026-12-05) |
|---|---|---|---|---|
| 1 | Project setup and test environment | Existing documentation | Environment and smoke-test logs | IMPLEMENTED |
| 2 | Notes core | 1 | Note behavior tests | IMPLEMENTED |
| 3 | Tasks core | 2 | Task and summary tests | IMPLEMENTED |
| 4 | SQLite persistence and relationships | 2–3; integrate earlier where required | Restart, transaction, relationship and invariant tests | IMPLEMENTED |
| 5 | CLI | 4 | CLI acceptance and contract tests | IMPLEMENTED |
| 6 | GUI | 4–5 | GUI acceptance and contract tests | IMPLEMENTED |
| 7 | Chatbot | 4–6 | Direct-tool and mock-LLM tests | IMPLEMENTED; formal live evaluation pending |
| 8 | MCP-based AI | 7 | MCP discovery, tool invocation and host tests | IMPLEMENTED; formal live evaluation pending |
| 9 | UI-less AI | 7–8; durable events from 4 | Policy, recovery and replay tests | IMPLEMENTED |
| 9B | UI-less AI with MCP (A6) | 9; approved specification amendment | Real MCP, server policy, event atomicity/recovery and A5 equivalence | IMPLEMENTED; evidence and final review in Stage 9B record |
| 10 | Cross-configuration verification | 5–9B | Full regression suite, operation equivalence and inspections | NOT STARTED |
| 11 | Benchmark harness and research experiments | 10; approved experiment protocol before formal trials | Raw trial records and independent evaluation | NOT STARTED |

The sequence follows AGENTS.md. Persistence may be introduced incrementally with the first feature that needs it; do not build a redundant in-memory application and then rewrite it. Dependencies do not require duplication of code. A deferred test remains tracked until its prerequisite exists.

The checklists below remain reusable stage instructions, not a retrospective
record of executed commands. Current implementation evidence is indexed in
[TEST_SPEC §12](TEST_SPEC.md#12-executed-stage-9b-verification) and the
[Stage 9B report](STAGE_9B_UILESS_MCP_AGENT.md#9-implementation-and-verification-record).
Stage 10 has not been started; an accumulated passing suite alone does not
replace its complete acceptance audit.

## 4. Stage 1 — Project setup and test environment

**Objective:** establish a minimal, reproducible Python development environment without implementing business features prematurely.

### Work packages

- [ ] Inspect repository contents and check the SRS/TEST_SPEC for inconsistencies. Report unresolved decisions relevant to the first increment.
- [ ] Propose a minimal package layout and dependency configuration. Use Python 3.11+ as proposed in the SRS; record actual Python and SQLite versions.
- [ ] Establish an isolated Python environment and pytest configuration. Do not require Ollama, MCP or a graphical display for core tests.
- [ ] Establish persistent log directories and safe local exclusions for generated logs, virtual environments, caches and databases.
- [ ] Define test helpers for temporary SQLite databases, a replaceable clock and stable fixture setup as needed. Build only helpers required by current tests.
- [ ] Verify test discovery and package import using a small smoke check. Record meaningful pre/post setup checks; do not report an artificial Red phase.
- [ ] Record the actual commands required to run the current test suite.

**Traceability:** NFR-07, NFR-09, EI-01 (initial foundation); TC-Q07, TC-Q09 (final verification in Stage 10). The environment smoke check is a development check, not a new SRS requirement.

**Gate:** clean installation/import in the selected environment, pytest collection and a verified smoke test, persistent log capture working. Core setup does not depend on the LLM or GUI. No application functionality is claimed yet.

**Mandatory evidence:** setup commands and versions, pre/post check results, test log path, START/END entries and proposed implementation decisions.

## 5. Stage 2 — Notes core

**Objective:** implement note operations through a single shared application service boundary.

| Increment | Behavior | Planned tests |
|---|---|---|
| 2.1 | Create a note, assign UUID and defaults | TC-N01, applicable TC-D08 |
| 2.2 | Reject blank or missing titles; normalize input | TC-N02, note portion of TC-D01 |
| 2.3 | Retrieve and edit notes with immutable ID/creation time | TC-N03, TC-N05 |
| 2.4 | List notes and archive/restore | TC-N06, TC-N10 (linked-task part deferred) |
| 2.5 | Literal case-insensitive search, tag/archive filters | TC-N07, TC-N08, note portion of TC-D06 |
| 2.6 | Add/remove normalized unique tags | TC-N09 |
| 2.7 | Delete notes; explicit unknown-ID errors | TC-N04 (linked-task part deferred), TC-N11 |

### Implementation guidance

- [ ] Implement typed note data and explicit service outcomes; use an injectable clock for timestamps.
- [ ] Introduce minimal SQLite persistence if required for tests rather than duplicating domain rules in a temporary implementation.
- [ ] Keep validation and search behavior in the shared core, including literal `%` and `_` handling and Unicode behavior.
- [ ] Add only the public operations required by FR-01–FR-08.
- [ ] Preserve and track any linked-task assertions that cannot run until tasks and relationships exist.

**Traceability:** FR-01–FR-08; applicable DR-01, DR-04–DR-08, EI-01, NFR-03, NFR-07. Full persistence and linked-task verification occurs in Stage 4.

**Gate:** note-only behavior passes its applicable tests; IDs, timestamps, validation and search invariants hold. Deferred relationship-dependent checks are explicitly listed, not marked PASS.

**Mandatory evidence:** Red/Green/Refactor logs for every increment, individual test logs and accumulated regression results.

## 6. Stage 3 — Tasks core

**Objective:** implement tasks, status transitions, priorities, due dates and summaries using the same service boundary and domain validation approach.

| Increment | Behavior | Planned tests |
|---|---|---|
| 3.1 | Create tasks with defaults and valid optional fields | TC-T01, TC-T02 (source-link portion integrated with Stage 4) |
| 3.2 | Reject invalid titles, priorities, dates and source IDs | TC-T03, task portion of TC-D01 |
| 3.3 | Retrieve, edit and delete tasks | TC-T04–TC-T06 |
| 3.4 | List/filter and literal search | TC-T07, TC-T08, task portion of TC-D06 |
| 3.5 | Change priority and set/change/clear due date | TC-T09, TC-T10 |
| 3.6 | Status transitions and completion timestamp invariants | TC-T11, TC-T12 |
| 3.7 | Overdue rules and injected reference date | TC-T13, TC-D02 |
| 3.8 | Unknown identifiers and summaries | TC-T14, TC-R04, TC-R05 |

### Implementation guidance

- [ ] Use SRS enum values LOW/MEDIUM/HIGH and TODO/IN_PROGRESS/DONE/CANCELLED.
- [ ] Use date-only deadlines; preserve nullability and distinguish UTC timestamps from local calendar dates.
- [ ] Treat due dates earlier than the reference date as overdue only for TODO and IN_PROGRESS.
- [ ] Set `completed_at` on entering DONE and clear it on leaving DONE.
- [ ] Derive summaries from stored state; do not maintain unnecessary independent counters.
- [ ] Resolve proposed interval-boundary/filter conventions from TEST_SPEC section 10 if needed before relying on them.

**Traceability:** FR-09–FR-18, FR-21; DR-01–DR-03, DR-07; applicable NFR-03, NFR-07.

**Gate:** applicable task and summary tests pass, including invalid inputs and date/status boundaries; note regression remains green. Record any relationship/persistence cases still pending Stage 4.

**Mandatory evidence:** TDD logs for each increment, fixed-clock/date inputs, actual regression results and pending cases.

## 7. Stage 4 — SQLite persistence and relationships

**Objective:** complete shared persistent storage, transactional behavior, note–task relationships and core data invariants before adding interaction adapters.

| Increment | Behavior | Planned tests |
|---|---|---|
| 4.1 | Link, relink and unlink tasks | TC-R01, TC-R02 |
| 4.2 | Retrieve tasks linked to a note | TC-R03 |
| 4.3 | Delete/archive notes and preserve linked tasks; delete tasks without modifying notes | TC-N04, TC-N10, TC-T02, TC-T03, TC-T05, TC-D07 |
| 4.4 | Transactions and rollback under invalid inputs or injected failure | TC-D03, applicable TC-T03 |
| 4.5 | Close/reopen database and verify persistence | TC-D04 |
| 4.6 | Stable ordering, Unicode and data invariants | TC-D01, TC-D02, TC-D05, TC-D06, TC-D08 |
| 4.7 | Durable note-created events with unique IDs; failed creation has no committed event | TC-A02 (repeat full autonomous integration in Stage 9) |
| 4.8 | Shared audit record foundation for successful and failed operations | Core portions of TC-Q06; adapter coverage in Stages 5–10 |

### Implementation guidance

- [ ] Use a small SQLite schema consistent with the SRS logical model; choose the physical representation of tags and events deliberately and log the decision.
- [ ] Enforce referential integrity and transactional operations; deleting a note must not delete tasks.
- [ ] Verify a single optional source note per task and preserve all unrelated records on mutation.
- [ ] Resolve the proposed relinking and missing-ID test conventions if necessary before implementing them.
- [ ] Ensure a successful note creation and its durable event cannot become inconsistently committed; test rollback and restart behavior.
- [ ] Provide a common audit mechanism that omits sensitive text by default.
- [ ] Use independent database snapshots/readers for state verification; do not let the implementation under test define its own oracle.

**Traceability:** FR-19–FR-20, remaining FR-01–FR-21 cases; DR-01–DR-08; AR-02; EI-01; NFR-03, NFR-06, NFR-07.

**Gate:** all core FR and DR tests pass, including relationship-dependent cases deferred from Stages 2–3. Persistence survives restart, transactions roll back correctly, durable note events exist, and shared service outcomes are ready for adapters.

**Mandatory evidence:** fault-injection and restart logs, independent before/after snapshots or their test evidence, schema decisions, actual full core regression results.

## 8. Stage 5 — CLI

**Objective:** expose all shared domain operations through a human-directed, non-interactive-capable command-line interface without using an LLM.

### Work packages

- [ ] Decide and document a minimal command syntax and error/output convention consistent with SRS and TEST_SPEC. Do not present proposed examples as already implemented.
- [ ] Write CLI contract tests before implementing command behavior, starting with help and note creation.
- [ ] Add commands for notes, tasks, links and summaries, each invoking the shared application service.
- [ ] Support human-readable output and parseable JSON output. Verify errors and meaningful exit status.
- [ ] Test non-interactive subprocess execution, Unicode inputs, invalid inputs and unknown identifiers.
- [ ] Verify applicable FR-01–FR-21 entries in the TEST_SPEC contract matrix and core audit metadata for CLI operations.
- [ ] Document actual CLI usage only after verification; obtain permission before changing existing protected documents.

**Traceability:** IR-01, IR-06, EI-01, EI-02; NFR-01–NFR-03, NFR-06, NFR-09; TC-I01, applicable TC-COV cases, TC-Q01–TC-Q03, TC-Q06, TC-Q09.

**Gate:** every shared operation has an applicable CLI path; outputs and errors verified; independent state comparison matches the core; core and CLI run without a display or LLM.

**Mandatory evidence:** command-line invocations, exit codes, JSON parse checks, audit checks and TDD/regression logs.

## 9. Stage 6 — GUI

**Objective:** provide a minimal Tkinter-based interface for the same domain functionality, without embedding business rules or an LLM.

### Work packages

- [ ] Propose the simplest usable arrangement of note/task lists, editors and controls.
- [ ] Write tests for controller/service interactions and GUI behavior before adding the corresponding controls.
- [ ] Implement note creation/editing, search, tags, archive and deletion controls.
- [ ] Implement task creation/editing, filtering, priority/status/due-date controls and overdue/summary views.
- [ ] Implement link/unlink and linked-task navigation.
- [ ] Verify invalid input feedback and cancel/confirm behavior for destructive actions.
- [ ] Run applicable contract cases with independent state checks; record GUI/display prerequisites.
- [ ] If a real or virtual display is unavailable, distinguish headless controller tests from blocked GUI acceptance tests. Do not claim GUI tests passed if only controller tests ran.

**Traceability:** IR-02, IR-06, EI-01, EI-03; NFR-01–NFR-03, NFR-06; TC-I02, applicable TC-COV cases, TC-Q01–TC-Q03, TC-Q06.

**Gate:** all shared capabilities accessible through GUI controls, including validation and destructive-action confirmation; state matches equivalent core/CLI operations; applicable actual GUI acceptance tests pass.

**Mandatory evidence:** TDD logs, GUI test output, display setup, manual checks explicitly labeled as manual and any screenshots only if actually captured.

## 10. Stage 7 — Reactive Chatbot with direct tools

**Objective:** implement a human-initiated conversational adapter that uses an LLM through replaceable provider and direct application tools, without MCP.

### Work packages

- [ ] Define the provider boundary and test double before integrating a real model.
- [ ] Implement typed tool definitions for the common domain operations and verify argument validation and service calls.
- [ ] Write deterministic tests for one user-initiated request and actual tool-result reporting.
- [ ] Add access to all shared domain operations; verify applicable contract cases.
- [ ] Add note-to-task extraction using the F3 fixture, with correct links, explicit dates and defaults.
- [ ] Test F4 ambiguity handling: ask for clarification before affected mutations; do not invent a deadline.
- [ ] Test malformed model output, unknown tools, invalid arguments, provider failures and misleading success claims.
- [ ] Ensure user-controlled note text is data, not privileged instructions.
- [ ] Integrate the proposed local Ollama provider with configurable model selection; keep it outside the default deterministic suite.
- [ ] Run a separately labeled live smoke/pilot check only when the model is available and authorized; preserve actual outcomes, not assumed model accuracy.

**Traceability:** IR-03, IR-06–IR-09; EI-01, EI-05, EI-07; NFR-01–NFR-04, NFR-06, NFR-07; TC-I03, applicable TC-I06–TC-I12, TC-COV, TC-Q01–TC-Q04, TC-Q06–TC-Q07. Formal live evaluation is in Stage 11.

**Gate:** mock-provider and direct-tool tests pass; no MCP traffic; failures and ambiguity are handled correctly; the local provider boundary is verified. Any unexecuted live checks are recorded separately.

**Mandatory evidence:** scripted inputs, tool invocation traces, actual outcomes, redacted logs and provider/version details when available.

## 11. Stage 8 — MCP-based AI

**Objective:** expose the same shared application operations through MCP and verify a user-initiated AI host using the protocol rather than direct tool integration.

### Work packages

- [ ] Inspect installed MCP SDK capabilities and record the actual version; select the minimum local transport/host arrangement needed for the experiment.
- [ ] Write protocol tests for server initialization, tool discovery and typed tool schemas.
- [ ] Map MCP tools to the shared service boundary. Do not reimplement domain validation.
- [ ] Test real protocol invocation of valid and invalid inputs, structured results and errors.
- [ ] Cover all shared operation contracts, including audit correlation metadata.
- [ ] Implement or configure the human-initiated host using the same replaceable LLM provider and comparable tool capabilities.
- [ ] Test extraction, ambiguity clarification, model failure and actual success reporting through MCP.
- [ ] Verify protocol-level traces distinguish MCP from the Chatbot's direct-tool path.
- [ ] Keep the configuration local by default; avoid introducing external services or data transfer.

**Traceability:** IR-04, IR-06–IR-09; EI-01, EI-04, EI-05, EI-07; NFR-01–NFR-04, NFR-06, NFR-07; TC-I04, applicable TC-I06–TC-I12, TC-COV, TC-Q01–TC-Q04, TC-Q06–TC-Q07.

**Gate:** actual MCP discovery and tool invocation verified; host initiates operations from a human request; authorized equivalent operations match direct-tool results. A direct function-call mock alone does not satisfy protocol acceptance.

**Mandatory evidence:** SDK and transport details, protocol test logs, tool traces and cross-adapter comparisons.

## 12. Stage 9 — UI-less AI

**Objective:** implement explicitly enabled, event-driven execution without a GUI or conversational session, using the same direct application tools as the Chatbot.

| Increment | Behavior | Planned tests |
|---|---|---|
| 9.1 | Disabled-by-default configuration and durable events | TC-A01, TC-A02 |
| 9.2 | Headless processing of supported actions and notes without actions | TC-I05, TC-A03, TC-A04 |
| 9.3 | External-to-LLM policy enforcement and prohibited operations | TC-A05, TC-I11, TC-Q05 |
| 9.4 | Idempotent event replay and recovery after interruption | TC-A06, TC-A07 |
| 9.5 | Event audit records and accurate outcomes | TC-A08, TC-I09, TC-Q06 |
| 9.6 | Invalid response, missing note and unavailable provider | TC-A09 |
| 9.7 | Dry-run, finite retry bound and subsequent legitimate execution | TC-A10–TC-A12 |
| 9.8 | Extraction and ambiguity handling; applicable tool coverage | TC-I06–TC-I08, TC-COV; TC-I13 in live evaluation |

### Implementation guidance

- [ ] Reuse durable events from Stage 4; implement a small persistent processing lifecycle rather than an unnecessary workflow platform.
- [ ] Keep autonomous execution disabled until explicitly enabled by configuration.
- [ ] Default policy permits reads and supported linked-task creation only; enforce permissions outside the model.
- [ ] Preserve successfully committed effects and prevent duplicates on repeated delivery, including after restart. Choose and document a stable recovery/deduplication approach before relying on it.
- [ ] Test interruption between task commit and event completion, not merely replay of an already successful event.
- [ ] Verify dry-run does not change domain data or permanently suppress later legitimate processing, subject to the approved TEST_SPEC convention.
- [ ] Record event ID, policy decision, proposed operation metadata, execution result, correlation ID and final status, without leaking sensitive text.
- [ ] Handle uncertain dates by reporting/skipping rather than guessing. A note cannot override the policy.
- [ ] Verify operation without display or chat session, with a mock provider and persistent database.

**Traceability:** IR-05–IR-09, AR-01–AR-08, EI-01, EI-05–EI-07, NFR-03–NFR-07; tests listed above.

**Gate:** mandatory autonomous tests pass; disabled state, policy denial, replay, crash recovery, dry-run and finite retry behavior are verified. Headless execution is demonstrated with actual state changes only under an enabled policy.

**Mandatory evidence:** event IDs and state transitions, policy decisions, fault-injection and restart results, independent state snapshots, TDD and regression logs.

## 12A. Stage 9B — Event-driven UI-less AI with MCP (A6)

Implement the scope in [STAGE_9B_UILESS_MCP_AGENT.md](STAGE_9B_UILESS_MCP_AGENT.md) after the owner approves the exact specification delta. Keep A5 direct and A4 human initiated. No formal trials or automatic progression to Stage 10/11.

| Increment | Work and required evidence |
|---|---|
| 9B.0 | Inspect current revision/state and source constraints; actual baseline regression; reviewable specification delta and explicit amendment approval |
| 9B.1 | Minimal shared tool contract/agent decision logic; preserve A3–A5 contracts; TDD and regression |
| 9B.2 | Autonomous stdio MCP server/client, discovered domain schemas, trusted event controls, server-side policy/evidence; actual subprocess tests |
| 9B.3 | Server-owned event transaction with durable claim; event/attempt session binding; read-after-write, atomic completion, termination/fencing and durable-state reconciliation; real fault windows |
| 9B.4 | One-pass A6 controller and CLI; disabled isolation, local provider, dry-run, retry/step/timeouts, accurate errors and results; no direct fallback |
| 9B.5 | Independent A5/A6 state equivalence, all 24 current domain contracts, denials, recovery/unknown outcomes, audit/privacy, dependency isolation and full accumulated regression |
| 9B.6 | Verified A6 operator documentation, traceability and evidence report; stop for owner review |

**Traceability:** IR-10, AR-09, EI-08 and all applicable existing FR/DR/IR/AR/EI/NFR cases; TC-AM01–TC-AM10, A6 variants of TC-A01–TC-A12 and TC-I05–TC-I11, TC-COV-AGENT_MCP-01–21. Count current shared tools at the inspected revision.

**Gate:** real MCP execution, authoritative server policy, no direct fallback, equivalent authorized state, atomic task/audit/completion behavior, safe lost-reply reconciliation, finite recovery, reusable dry-run and concurrent-worker exclusion pass with persistent evidence. No provisional result is reported as committed. Retain all original Stage 9 evidence and commands. Every production increment and fix follows Red/Green/Refactor.

## 13. Stage 10 — Cross-configuration verification

**Objective:** verify that all six configurations obey the same domain contracts and that the system satisfies the mandatory deterministic acceptance requirements before research trials.

### Work packages

- [ ] Implement or complete the parameterized operation-coverage matrix defined in TEST_SPEC (TC-COV and TC-I06). Exercise FR-01–FR-21 through the appropriate boundary in each configuration.
- [ ] Compare independent normalized state snapshots for equivalent authorized operations. Verify policy-denied operations separately; do not circumvent the autonomous policy to achieve apparent equivalence.
- [ ] Verify all applicable TC-Q01–TC-Q10 checks: consistency, maintainability, reliability, local privacy, policy enforcement, auditability, testability, reproducibility, headless portability and timing instrumentation.
- [ ] Inspect the adapters for duplicated business rules or direct database mutation bypasses.
- [ ] Test local-only operation with external network access blocked while allowing the configured local model provider where necessary.
- [ ] Verify runtime audit records for successful and rejected operations in each configuration.
- [ ] Verify deterministic tests can run with clocks and LLMs replaced by test doubles and without live model inference.
- [ ] Run core and CLI without a display server. Distinguish real GUI acceptance from headless unit/controller tests.
- [ ] Review requirement-to-test traceability against TEST_SPEC section 8; record missing, failed, blocked, not-run and genuinely non-applicable checks.
- [ ] Use a new TDD cycle for each discovered defect or missing behavior; rerun the full accumulated suite after fixes.

**Traceability:** IR-06, EI-01, NFR-01–NFR-10, applicable FR/DR/IR/AR/EI requirements; TC-I06, TC-COV, TC-Q01–TC-Q10 and any remaining deterministic contract tests. Research-artifact checks requiring an actual trial are completed in Stage 11; synthetic artifacts may verify instrumentation now.

**Gate:** all applicable mandatory deterministic tests and inspections required for software acceptance pass. No unresolved policy, transaction or replay-safety violation is acceptable. Deferred research-only checks are clearly separated from deterministic acceptance and tracked for Stage 11.

**Mandatory evidence:** full regression logs, operation-coverage matrix outcomes, independent state comparison evidence, inspection findings, traceability gaps, privacy checks and final acceptance status.

## 14. Stage 11 — Benchmark harness and research experiments

**Objective:** produce reproducible empirical evidence for the research chapter, using a tested benchmark harness and an owner-approved experimental protocol. This stage is divided into sub-stages with an explicit gate before formal data collection.

### 11A. Instrumentation and benchmark harness (TDD)

- [ ] Implement fixture restoration and independently specified state oracles; test detection of missing, incorrect and unintended state changes.
- [ ] Define consistent start/end boundaries, monotonic timing and action-source recording; distinguish human completion time from automated processing time.
- [ ] Record software revision, environment, configuration, model version, inference settings, fixture identity, scenario, run ID, operation trace and outcome.
- [ ] Test record export and retention, including failed trials, missing metrics and genuinely non-applicable cases.
- [ ] Verify measurement code with controlled synthetic inputs; do not treat synthetic results as empirical performance or human usability evidence.
- [ ] If the autonomy coefficient is adopted, test its calculation against the predefined decision inventory and zero-denominator case. Do not define a decision as an arbitrary tool call or token.
- [ ] Run a pilot to identify technical blockers and select feasible measurement settings. Label all pilot data explicitly and keep it separate from formal trials.

**Traceability:** ER-01–ER-08, NFR-08, NFR-10; TC-E01–TC-E08, TC-Q08, TC-Q10. TC-E07 is conditional on adopting the optional metric.

**Gate:** harness, independent evaluator and export mechanisms verified by deterministic tests; pilot outcomes clearly labeled and retained.

### 11B. Experimental protocol approval

Before formal trials, obtain explicit approval of the protocol and prepare `docs/EXPERIMENT.md` only when authorized. Define:

- Exact local LLM checkpoint/version, inference parameters and provider configuration; equivalent applicable capabilities across AI treatments.
- Hardware and software environment; warm-up and run ordering; number of repetitions and rationale.
- Scenario fixtures, expected outcomes, applicability matrix and independent evaluation rules, including acceptable semantic matching for generated task titles.
- Precise timing boundaries and human-interaction counting conventions; participant protocol if actual human usability measurements are planned.
- Failure/ambiguity handling, missing-data treatment, raw record schema and aggregation method.
- Optional autonomy decision inventory and counting rules, if used.
- Threats to validity and the limits of the non-factorial design.

Do not select favorable outcomes retrospectively or change the oracle after seeing formal trial results. Amendments require documentation, approval and clear separation of affected trial sets.

**Gate:** approved and frozen experimental protocol. No formal data collection before this gate.

### 11C. Execute the scenarios

Use the fixtures and expected outcomes in TEST_SPEC, not a newly invented dataset. The following matrix reproduces the planned scenario applicability from TEST_SPEC section 7.2:

| Scenario | CLI | GUI | Chatbot | MCP | UI-less AI (A5) | UI-less AI + MCP (A6) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| SC-01 — Create note | Y | Y | Y | Y | N/A | N/A |
| SC-02 — Create task | Y | Y | Y | Y | N/A | N/A |
| SC-03 — Search notes | Y | Y | Y | Y | N/A | N/A |
| SC-04 — Update selected tasks | Y | Y | Y | Y | N/A | N/A |
| SC-05 — Extract tasks | Y | Y | Y | Y | Y | Y |
| SC-06 — Ambiguous deadlines | Y | Y | Y | Y | Y | Y |
| SC-07 — Task summary | Y | Y | Y | Y | N/A | N/A |
| SC-08 — Autonomous event and replay | N/A | N/A | N/A | N/A | Y | Y |

`Y` means applicable, not passed. For SC-05/SC-06 the human performs interpretation in CLI/GUI, while AI configurations use the appropriate tool path. UI-less AI uses a corresponding event; its policy remains in force. The matrix contains 34 applicable scenario/configuration pairs before repetitions (31 original plus A6 SC-05/SC-06/SC-08). If an approved protocol changes applicability, explicitly reconcile it with the baseline and record the reason.

- [ ] Restore verified initial state before every trial, including relevant event state.
- [ ] Execute the approved number of trials in each applicable treatment.
- [ ] Retain all raw trial records, including failures, interruptions and unavailable metrics.
- [ ] Run TC-I12 and TC-I13 with the reference live LLM and record actual state-based outcomes, ambiguity handling and failure reporting.
- [ ] Evaluate each trial with the independent oracle; never rely solely on generated claims of success.
- [ ] Keep human, simulated-user and automated execution records distinguishable.
- [ ] Do not count N/A as failure or missing metrics as zero.

**Gate:** the planned applicable trials have been executed or explicitly recorded as incomplete/blocked, with raw evidence and reproducible conditions. Incomplete data collection must not be presented as a completed experiment.

### 11D. Analysis and research deliverables

- [ ] Calculate success rates, elapsed-time statistics, human interactions, domain operations, state errors, observable token usage and repeatability as defined in the approved protocol.
- [ ] If adopted, compute the autonomy coefficient using the agreed inventory; mark undefined cases correctly.
- [ ] Compare CLI/GUI, direct Chatbot/MCP and direct Chatbot/UI-less AI while acknowledging differences in initiation, policy and workflow scope.
- [ ] Distinguish observed associations from isolated causal effects. The four AI configurations cover a 2 x 2 initiation/integration layout; authorization and interaction remain confounds, and the six configurations are not a full factorial design over all factors.
- [ ] Produce reproducible tables and figures using actual collected data, with links to the corresponding local result artifacts.
- [ ] Record limitations, failed scenarios, variability, hardware/model dependencies and any protocol deviations.
- [ ] Prepare material for the planned 20–25-page monograph chapter only when requested; do not claim scientific novelty or successful hypotheses without evidence.

**Mandatory evidence for Stage 11:** TDD logs for the harness, pilot and formal run separation, approved protocol reference, raw JSONL or equivalent structured trial records, independent oracle results, analysis commands, generated tables/figures and an honest completion report.

## 15. Coverage and dependency checkpoints

This table identifies the main planned verification points. It supplements, rather than replaces, the complete requirement-to-test matrix in TEST_SPEC section 8.

| SRS requirement group | Main implementation stages | Final verification point |
|---|---|---|
| FR-01–FR-08 (notes) | 2, 4 | 4 and adapter coverage in 10 |
| FR-09–FR-18 (tasks) | 3, 4 | 4 and adapter coverage in 10 |
| FR-19–FR-20 (links) | 4 | 4 and adapter coverage in 10 |
| FR-21 (summary) | 3–4 | 4 and adapter coverage in 10 |
| DR-01–DR-08 (data rules) | 2–4 | 4 |
| IR-01–IR-02 (CLI/GUI) | 5–6 | 10 |
| IR-03–IR-04 (Chatbot/MCP) | 7–8 | 10 deterministic; 11 live trials |
| IR-05 (UI-less AI) | 9, 9B | 10 deterministic; 11 live trials |
| IR-06–IR-09 (coverage/extraction/ambiguity/reporting) | 5–9 | 10 deterministic; 11 live trials |
| AR-01–AR-09 (autonomous execution) | 4, 9, 9B | 9B–10 |
| IR-10, EI-08 (A6 transport and boundary) | 9B | 9B–10; live trials in 11 |
| EI-01–EI-08 (interfaces) | 2–9B | 10 |
| NFR-01–NFR-10 (quality) | Throughout implementation | 10; trial evidence in 11 |
| ER-01–ER-08 (experiments) | 10–11 | 11, with ER-07 metric conditional |

At each gate use the actual applicable test IDs and parameter variants, not only a broad requirement-range label. Keep a list of deferred cases and their dependency, and close or explicitly report them at the designated verification point.

## 16. Open decisions and change control

The table retains the original decision checkpoints, consistent with SRS
section 9 and TEST_SPEC section 10. The implementation choices for Stages 1–9B
were resolved during their authorized increments and recorded in the persistent
development log and operator guides. Examples include case-insensitive tag
removal, inclusive/intersecting filters, replacement on relink, linked-task
timestamps on note deletion, reviewed conversational mutations and reusable
dry-run. They are no longer prerequisites awaiting a first decision. Research,
license/publication and any new requirement changes still need the relevant
owner approval; existing implementation approval is not trial authorization.

| Decision | Required before |
|---|---|
| Proposed local single-user Python/SQLite stack and minimal layout | Stage 1 implementation |
| Exact tag-removal and missing-identifier conventions | Relevant note/task tests |
| Inclusive due-date range endpoints and combined filter semantics | Stage 3 filtering |
| Relinking semantics and physical storage details | Stage 4 relationship work |
| CLI syntax, JSON/error schema and GUI control identifiers | Stages 5–6 relevant contract tests |
| Provider interface, tool schemas and local MCP transport | Stages 7–8 |
| Event recovery, deduplication keys, retry bounds and dry-run semantics | Stage 9 relevant tests |
| Exact LLM checkpoint, inference parameters and semantic matching rules | Approved Stage 11 protocol |
| Trial counts, participant protocol and analysis conventions | Approved Stage 11 protocol |
| Optional autonomy metric and performance/accuracy thresholds, if any | Approved Stage 11 protocol |
| License, publication and repository visibility | Any corresponding change or release |

Log proposed implementation decisions and alternatives. If a choice changes requirements or planned acceptance semantics, request explicit approval before adopting it. Do not edit SRS, TEST_SPEC, README or AGENTS without permission. Do not create an SDD. No commit, push, branch creation, PR or repository setting change is implied by authorization to implement code.

## 17. Stage completion report template

Use this structure in the persistent development log and in the user-facing report. Values below are placeholders, not evidence.

```text
Stage: <number and title>
Status: <PASS / FAIL / BLOCKED / INCOMPLETE>
Start/end UTC: <actual timestamps>
Starting revision: <actual revision>
Requirements: <implemented / deferred IDs>
Tests: <actual test IDs and variants>
Red: <observed results and evidence paths>
Green: <observed results and evidence paths>
Refactor: <changes or reason none were necessary; results>
Regression: <actual counts, exit status, duration>
Inspections: <actual findings>
Changed files: <paths>
Development log: <path>
Test logs: <paths or run IDs>
Experiment records: <paths or N/A>
Open issues / deferred checks: <details>
Decisions requiring approval: <details>
Git status: <actual state; authorized commits/pushes only>
Next stage: <proposal; await authorization unless batch approved>
```

## 18. Initial assignment for Codex

Read AGENTS.md, README.md, docs/SRS.md, docs/TEST_SPEC.md and docs/plan.md in full. Inspect the current repository and summarize any inconsistencies or implementation-blocking decisions. Propose the smallest viable Python package structure and test setup for Stage 1. Do not implement later stages or modify existing specifications without explicit authorization. Follow the mandatory logging rules for inspection and subsequent development. Wait for the owner's approval of material open decisions and the assigned implementation scope.

When Stage 1 is authorized, execute it using the entry checklist, meaningful pre/post verification, persistent logs and the stage acceptance gate. For every subsequent production behavior, perform and document Red → Green → Refactor. At each stage boundary, report actual evidence and stop for review unless a larger batch has been explicitly authorized. Never commit or push without specific permission.

## 19. Revision history

| Version | Date | Description |
|---|---|---|
| 0.1 | 2026-12-03 | Initial detailed implementation sequence aligned with SRS v0.1, TEST_SPEC v0.1 and AGENTS.md; mandatory TDD and persistent evidence at every stage. |
| 0.2 | 2026-12-04 | Add Stage 9B for A6, transport/session acceptance and the 34-pair research applicability matrix; Stage 10/11 gates retained. |

## 20. Stage 9B implementation status — 5 December 2026

The original Stage 9B reference commit is historical. Work was implemented on
`26846cba314811c96cd69b8dacbbd87351cecfed` plus local changes; no commit or push
was made during Stage 9B. The owner approved the exact A6 specification amendment
before production work. IR-10, AR-09, EI-08, TC-AM01–10 and A6 variants were added
under that approval; the documentation completion step changes no normative
requirements or expected outcomes.

| Increment | Recorded outcome |
|---|---|
| 9B.0 | Actual pre-change baseline: 1049 tests passed; amendment prepared and approved. |
| 9B.1 | Shared tool backend/planner; TDD and 1075-test regression passed. |
| 9B.2 | Real autonomous MCP server/client, session policy and provisional execution; 1139-test regression passed. |
| 9B.3 | Actual process/fault windows, fenced reconciliation and replay protection; 1175-test regression passed. |
| 9B.4 | Headless controller/CLI, bound final reports and fail-closed shutdown; 1247-test regression passed. |
| 9B.5 | All 24 tool contracts, independent workflow/state/audit oracles, dependency and local-network isolation; 1346-test regression passed. |
| 9B.6 | Existing operator documentation, preserved requirement/test baseline and evidence index; final verification recorded in the Stage 9B completion report. |

See the [Stage 9B report](STAGE_9B_UILESS_MCP_AGENT.md#9-implementation-and-verification-record)
for exact run IDs, Red/Green/Refactor evidence, final test output and remaining
limitations. Logs are retained locally and ignored by Git. No formal trials,
live-model evaluation or scientific chapter rewrite occurred in this stage.
The next proposed work is Stage 10: audit every applicable six-configuration
contract and quality requirement, add failing tests for any missing behavior,
resolve defects through TDD and retain the acceptance matrix and logs. Stop for
owner review before beginning it. Stage 11 remains separate and requires an
approved experimental protocol before formal data collection.
