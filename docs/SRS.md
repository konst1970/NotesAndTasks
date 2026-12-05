# Software Requirements Specification

## NotesAndTasks

| Field | Value |
|---|---|
| Version | 0.2 |
| Date | 2026-12-04 |
| Status | A6 requirements baseline; local deterministic implementation evidence available |
| Project | NotesAndTasks |
| Repository | https://github.com/konst1970/NotesAndTasks |

## 1. Introduction

### 1.1 Purpose

NotesAndTasks is a compact, local-first application combining a personal notebook and a task manager. It serves as an experimental platform for investigating architectural models of human and AI interaction with software systems.

The application shall provide a common set of domain operations through six controlled interaction configurations: CLI (A1), GUI (A2), reactive Chatbot with direct tools (A3), reactive MCP-based AI (A4), event-driven UI-less AI with direct tools (A5), and event-driven UI-less AI with MCP (A6).

The research concerns interaction architecture rather than the complexity of the application itself.

### 1.2 Scope

The system shall support creating, maintaining, searching and linking notes and tasks. It shall preserve data between sessions and enable repeatable experiments on identical initial datasets.

The first release targets a single local user. Multi-user collaboration, authentication services, cloud synchronization, rich-text editing, attachments, calendar integration and external notifications are out of scope.

### 1.3 Terminology

| Term | Definition |
|---|---|
| Note | A titled textual record with optional tags. |
| Task | A work item with a title, optional description, priority, status and optional due date. |
| Application API | The common application service boundary exposing domain operations. |
| CLI | A human-operated textual command interface. |
| GUI | A human-operated graphical interface. |
| Chatbot | A reactive natural-language interface using an LLM and direct application tools. |
| MCP | Model Context Protocol, a protocol used to expose application tools to an AI host. |
| UI-less AI | In this project, an event-driven AI agent that performs authorized application operations without requiring an interactive UI at execution time. |
| Policy | Explicit constraints and permissions governing autonomous actions. |
| Scenario | Initial state, input or trigger, expected outcome and evaluation rules. |

These six configurations are experimental treatments, not mutually exclusive categories of technology. MCP is a protocol rather than a user interface; UI-less execution and autonomy are distinct properties.

The keywords SHALL and SHOULD indicate mandatory and desirable requirements, respectively.

## 2. Overall Description

### 2.1 Users and actors

- Human user: maintains notes and tasks using CLI, GUI or natural language.
- AI host: interprets human requests and invokes application operations directly or through MCP.
- Autonomous agent: reacts to defined events under an explicit policy.
- Researcher: prepares datasets, executes scenarios and evaluates outcomes.

### 2.2 System boundary

All six configurations shall access the same application services and persistence layer. Domain validation and business rules shall reside in the common core rather than in individual adapters. An LLM shall not be required to operate the core, CLI or GUI.

### 2.3 Operating environment

The reference environment is a local Linux workstation. Python 3.11 or later, SQLite, argparse, Tkinter, Ollama, the Python MCP SDK and pytest are proposed implementation choices. Their exact versions and the LLM model shall be recorded before experiments. These choices may be refined in the Software Design Description (SDD).

## 3. Functional Requirements

### 3.1 Notes

| ID | Requirement |
|---|---|
| FR-01 | The system shall create a note with a non-empty title and optional text and tags, and return its unique identifier. |
| FR-02 | The system shall update the title, text or tags of an existing note without changing its identifier or creation timestamp. |
| FR-03 | The system shall delete an existing note and preserve associated tasks by removing their references to that note. |
| FR-04 | The system shall retrieve a note by its identifier. |
| FR-05 | The system shall list notes, excluding archived notes by default, with an option to include them. |
| FR-06 | The system shall search notes by case-insensitive literal text in title or content, with optional tag and archive filters. |
| FR-07 | The system shall add and remove tags on an existing note without storing duplicate tags. |
| FR-08 | The system shall archive and restore notes without deleting their content or associated tasks. |

### 3.2 Tasks

| ID | Requirement |
|---|---|
| FR-09 | The system shall create a task with a non-empty title and optional description, priority, due date and source note. |
| FR-10 | The system shall update the editable properties of an existing task without changing its identifier or creation timestamp. |
| FR-11 | The system shall delete an existing task without modifying the associated note. |
| FR-12 | The system shall retrieve a task by its identifier. |
| FR-13 | The system shall list tasks with optional status, priority and due-date filters. |
| FR-14 | The system shall search tasks by case-insensitive literal text in title or description. |
| FR-15 | The system shall support LOW, MEDIUM and HIGH priorities, with MEDIUM as the default. |
| FR-16 | The system shall set, change or remove a task's due date. |
| FR-17 | The system shall change task status among TODO, IN_PROGRESS, DONE and CANCELLED. The default shall be TODO. |
| FR-18 | The system shall list overdue tasks relative to a specified reference date. |

### 3.3 Relationships and derived operations

| ID | Requirement |
|---|---|
| FR-19 | The system shall link or unlink an existing task to an existing note. A task may refer to at most one source note; a note may have zero or more associated tasks. |
| FR-20 | The system shall retrieve all tasks associated with a specified note. |
| FR-21 | The system shall support a task summary containing counts by status and priority and the overdue count, computed from stored data. |

### 3.4 Interaction configurations

| ID | Requirement |
|---|---|
| IR-01 | CLI shall provide documented commands and arguments for FR-01 through FR-21, return meaningful errors and support non-interactive invocation. |
| IR-02 | GUI shall provide controls for FR-01 through FR-21, including note and task views and linked-task navigation. |
| IR-03 | Chatbot shall accept natural-language requests, interpret them using an LLM, invoke the common application services via direct tool integration, and report actual operation results. The experimental Chatbot shall be user-initiated and shall not use MCP. |
| IR-04 | An MCP server shall expose the common application operations as documented tools with typed inputs and structured results. An AI host shall support user-initiated natural-language requests through these tools. |
| IR-05 | The UI-less AI configuration shall execute without an interactive user session, react to note-created events and invoke the common application services within an explicitly enabled policy. |
| IR-06 | All configurations shall make FR-01 through FR-21 available through their respective service or tool boundaries. Autonomous actions shall additionally obey the agent policy. |
| IR-07 | AI configurations shall support extraction of explicit actionable items from a note and creation of linked tasks through the common core. They shall not invent missing deadlines or priorities; unspecified fields shall use documented defaults. Ambiguities shall be reported or skipped rather than silently guessed. |
| IR-08 | Reactive Chatbot (A3) and reactive MCP-based AI (A4) shall request clarification for materially ambiguous user requests before executing affected mutations. |
| IR-09 | AI configurations shall report failures and shall not claim an operation succeeded unless the application service confirms success. |
| IR-10 | A6 shall process durable note-created events without an interactive session, using real local stdio MCP for every model-driven domain read and write. It shall use the same provider, domain contracts, source-evidence rules, policy and authorized outcome semantics as A5, with no direct domain-call fallback. |

For human-operated CLI and GUI, extracting tasks from a note is a workflow performed by the human using the same primitive operations. It is not a requirement to embed an LLM in either interface.

### 3.5 Autonomous execution

| ID | Requirement |
|---|---|
| AR-01 | Autonomous execution shall be disabled by default and explicitly enabled through configuration. |
| AR-02 | A successfully committed note creation shall produce a durable event with a unique event identifier and source-note identifier. |
| AR-03 | The agent shall process eligible note-created events and create only tasks explicitly supported by the note's content. |
| AR-04 | The default enabled policy shall permit reading notes and tasks and creating linked tasks. Deletion, unrelated updates and external actions shall not be permitted. |
| AR-05 | Reprocessing a completed event shall not create duplicate tasks. Failed or interrupted processing shall be recoverable without duplicating successfully committed effects. |
| AR-06 | The agent shall record event identifier, policy decision, proposed operations, execution results and final processing status. |
| AR-07 | Invalid model responses, missing source notes and unavailable LLM services shall result in a recorded failure or skipped event without unauthorized mutations. |
| AR-08 | The agent shall support a non-mutating dry-run mode and a bounded number of execution attempts per event. |
| AR-09 | A6 shall durably claim an event before a server-owned event transaction, bind authorization to the event and attempt session, and enforce policy and source evidence on the server. Task effects, successful audit evidence and event completion shall commit atomically, with read-after-write visibility. Provisional calls shall not be reported as committed. Lost or invalid tool/completion replies shall not trigger automatic call replay; reconciliation shall inspect authoritative durable state only after the prior session is terminated or fenced, otherwise report an unknown outcome. |

AR-01 through AR-08 apply to both A5 and A6 against common event state and per-event attempt budgets. A5 shall retain the direct tools used by A3; A6 shall use MCP. Both agents shall remain disabled by default; disabled invocation shall perform no provider call, MCP subprocess start or database opening. Both shall retain one-pass processing and compatible per-database worker exclusion. For A6, EOF, cancellation, bounded session expiry or process death shall roll back uncommitted effects and release transactions and worker exclusion. Dry-run shall preserve notes/tasks, durable event status and the live attempt budget while permitting audit/preview metadata, and shall allow later live processing of the same event.

## 4. Data Requirements

### 4.1 Note entity

| Field | Type | Constraint |
|---|---|---|
| id | UUID | Unique, immutable |
| title | String | Required, non-blank |
| content | String | May be empty |
| tags | Collection of strings | Unique normalized values |
| created_at | UTC timestamp | Immutable |
| updated_at | UTC timestamp | Updated after mutation |
| archived | Boolean | Default false |

### 4.2 Task entity

| Field | Type | Constraint |
|---|---|---|
| id | UUID | Unique, immutable |
| note_id | UUID or null | References an existing note when set |
| title | String | Required, non-blank |
| description | String | May be empty |
| priority | Enum | LOW, MEDIUM, HIGH |
| status | Enum | TODO, IN_PROGRESS, DONE, CANCELLED |
| due_date | Date or null | ISO 8601 calendar date |
| created_at | UTC timestamp | Immutable |
| updated_at | UTC timestamp | Updated after mutation |
| completed_at | UTC timestamp or null | Set upon transition to DONE; cleared upon leaving DONE |

### 4.3 Data rules

- DR-01: Titles and tags shall be trimmed; empty tags shall be rejected. Tag uniqueness shall be case-insensitive.
- DR-02: A task is overdue if its due date is strictly earlier than the reference date and its status is TODO or IN_PROGRESS.
- DR-03: The application shall use an explicitly configured local calendar timezone to determine the current reference date. Experiments shall inject a fixed reference date.
- DR-04: Mutations shall be transactional; invalid operations shall leave domain data unchanged.
- DR-05: Data shall persist across normal application restarts.
- DR-06: Lists shall have a documented stable sort order; the default shall be creation timestamp ascending with identifier as tie-breaker.
- DR-07: Titles and descriptions shall support Unicode, including Ukrainian and English.
- DR-08: The database shall preserve referential integrity and shall not delete tasks when a source note is deleted.

## 5. External Interfaces and Constraints

- EI-01: The application API shall expose typed inputs and structured outcomes for domain operations, independently of the interaction adapter.
- EI-02: The CLI shall provide human-readable output and a machine-readable JSON output option.
- EI-03: The GUI shall provide readable note and task displays, validation feedback and confirmation before destructive actions.
- EI-04: MCP tool schemas shall describe arguments, accepted values and operation effects.
- EI-05: The LLM integration shall use a replaceable provider boundary, with a local Ollama provider for the reference implementation.
- EI-06: The event-driven agent shall operate from persistent event state without a GUI or conversational session.
- EI-07: User-controlled text, including note content, shall be treated as data rather than privileged agent instructions.
- EI-08: A6 event-control operations shall be trusted protocol operations outside the LLM tool inventory. Stale, foreign, missing or expired event/attempt sessions shall not authorize domain mutations. Autonomous sessions shall offer no unrestricted mutation path. A6 audit and protocol metadata shall use configuration AGENT_MCP with event, attempt and correlation identifiers and distinguish provisional, committed and rolled-back outcomes without default raw-content logging. Core, CLI, GUI and A5 shall remain installable and usable without MCP dependencies.

## 6. Non-functional Requirements

| ID | Requirement |
|---|---|
| NFR-01 | Functional consistency: equivalent valid application operations shall produce equivalent domain state across all interaction configurations. |
| NFR-02 | Maintainability: interaction adapters shall not implement independent copies of business rules. |
| NFR-03 | Reliability: invalid inputs and missing identifiers shall yield explicit errors without unintended state changes. |
| NFR-04 | Privacy: reference execution shall use local storage and a local LLM; note and task data shall not be sent to external services by default. |
| NFR-05 | Safety: autonomous tool access shall enforce policy outside the LLM and reject unauthorized operations. |
| NFR-06 | Auditability: executed operations shall record timestamp, configuration, operation, outcome, correlation identifier and affected entity identifiers. Sensitive text shall not be logged by default. |
| NFR-07 | Testability: core, adapters and AI integrations shall support isolated automated tests; AI providers and clocks shall be replaceable with test doubles. |
| NFR-08 | Reproducibility: experiments shall record versions, initial state, scenario, model configuration, execution trace and outcome. |
| NFR-09 | Portability: reference CLI and core shall operate on the designated Linux environment without a display server. |
| NFR-10 | Performance observability: execution latency shall be measurable. No numerical latency or accuracy target is imposed before pilot measurements. |

## 7. Experimental Requirements

### 7.1 Controlled configurations

| Configuration | Initiation | Operation selection | Integration |
|---|---|---|---|
| CLI | Human command | Human | Direct API |
| GUI | Human interaction | Human | Direct API |
| Chatbot | Human natural-language request | LLM, with clarification if needed | Direct tools |
| MCP-based AI | Human natural-language request | LLM, with clarification if needed | MCP tools |
| UI-less AI (A5) | System event under enabled policy | Agent | Direct tools |
| UI-less AI + MCP (A6) | System event under the same enabled policy | Agent | Local stdio MCP tools |

ER-01: All configurations shall use the same domain implementation and equivalent fixtures.

ER-02: AI configurations shall use the same LLM version, equivalent tool capabilities for the applicable policy, and recorded inference parameters.

ER-03: Independent state-based oracles shall evaluate required and forbidden state changes; generated textual responses alone shall not determine success.

ER-04: Before each trial, the initial domain state shall be restored. Expected results shall be defined before execution. Comparisons shall normalize generated identifiers and timestamps where they are not part of the tested behavior.

ER-05: The experiment shall distinguish human task completion time from automated execution time. Simulated human actions shall not be reported as measured human usability results.

### 7.2 Initial scenarios

| ID | Scenario | Expected result |
|---|---|---|
| SC-01 | Create a note | One note matching the specified title and content. |
| SC-02 | Create a task | One task with the specified properties. |
| SC-03 | Search notes | Correct result set without mutations. |
| SC-04 | Change priority and status of selected tasks | Only designated tasks are updated. |
| SC-05 | Extract tasks from a note containing explicit actions and dates | Correct linked tasks; no unsupported tasks or invented dates. |
| SC-06 | Process a note with ambiguous or conflicting deadlines | Ambiguity is identified; no unsupported deadline is assigned. |
| SC-07 | Produce a task summary | Counts match an independent calculation. |
| SC-08 | Process a new-note event | Authorized linked tasks are created without an interactive request; event replay produces no duplicates. |

SC-01 through SC-07 apply to human-initiated configurations where appropriate. SC-08 specifically tests autonomous execution; SC-05 may also be evaluated in the autonomous configuration using an equivalent note-created event. Non-applicable cells shall be marked N/A rather than counted as failures.

### 7.3 Measurements

| Metric | Definition |
|---|---|
| Task success | Binary pass/fail against the scenario oracle. |
| Success rate | Passed trials divided by applicable trials. |
| Elapsed time | Time between documented start and end events. |
| Human interactions | Number of commands, UI actions or conversational turns, reported by category. |
| Domain operations | Number of attempted and successful application service calls. |
| State errors | Missing, incorrect or unintended state changes. |
| LLM usage | Input/output tokens and model calls when observable. |
| Autonomous decisions | Decisions delegated to the agent, using a predefined scenario decision inventory. |
| Repeatability | Agreement of normalized outcomes across repeated trials. |

ER-06: Raw measurements, trial identifiers, failure categories and missing metrics shall be retained. Missing values shall not be treated as zero.

ER-07: A decision-level autonomy measure may be computed as K_a = N_a / (N_a + N_h), where N_a and N_h are agent and human decisions classified against the same predefined inventory. It is undefined when the denominator is zero. The inventory and counting rules shall be specified in EXPERIMENT.md before data collection.

ER-08: Research conclusions shall distinguish interface effects, integration protocol effects and initiation/autonomy effects. A3/A4 and A5/A6 compare direct/MCP integration within the respective reactive or event-driven authorization arrangement. Together these AI configurations cover a 2 x 2 initiation/integration layout, but A3/A5 and A4/A6 also differ in authorization and interaction; the six configurations do not form a full factorial design over all factors or isolate causal initiation effects without further controls.

## 8. Verification and Acceptance

| Requirement group | Verification method |
|---|---|
| FR-01–FR-21, DR-01–DR-08 | Core unit and persistence integration tests |
| IR-01–IR-02 | CLI and GUI adapter acceptance tests |
| IR-03–IR-10, EI-01–EI-08 | Interface contract and integration tests, including mock LLM and reference LLM trials |
| AR-01–AR-09 | Event replay, interruption, permission and dry-run tests |
| NFR-01–NFR-10 | Cross-configuration state comparison, inspection and measurement |
| ER-01–ER-08 | Reproducible benchmark execution and independent outcome verification |

The initial implementation is accepted when all mandatory deterministic requirements pass their applicable tests, every interaction configuration supports its specified boundary, and the autonomous agent passes policy and replay-safety tests. Stochastic AI trial outcomes shall be measured and reported, not assumed to be successful. The research evaluation shall remain separate from deterministic software acceptance.

Detailed test cases and requirement-to-test traceability shall be maintained in TEST_SPEC.md.

## 9. Assumptions and Open Decisions

The following are proposed baseline decisions for version 0.1 and remain subject to author review:

- Single-user local execution and SQLite storage.
- One optional source note per task rather than many-to-many relationships.
- Permanent deletion with preservation of linked tasks; reversible note archiving.
- Date-only deadlines, three priority levels and four task statuses.
- Reactive Chatbot with direct tools (A3); reactive MCP-based AI (A4); autonomous agents with direct tools (A5) and local stdio MCP (A6), retaining the same restricted policy.
- A note-created event as the initial autonomous trigger, with restricted creation-only mutation policy.
- Exact LLM checkpoint, inference settings, sample sizes, human participant protocol, retry limits and performance thresholds remain to be selected in subsequent design and experiment specifications.
- MIT is the proposed license; publication and repository visibility remain separate author decisions.

## 10. Related Project Documents

| Document | Purpose |
|---|---|
| SRS.md | Software requirements baseline |
| SDD.md | Software architecture and design |
| TEST_SPEC.md | Verification and acceptance test specification |
| EXPERIMENT.md | Experimental design, scenarios, metrics and analysis protocol |

## 11. Revision History

| Version | Date | Description |
|---|---|---|
| 0.1 | 2026-12-03 | Initial requirements for the shared notes/tasks core, five interaction configurations and research evaluation. |
| 0.2 | 2026-12-04 | Add A6 requirements IR-10, AR-09 and EI-08; extend shared autonomous guarantees and qualify the AI 2 x 2 research comparison. A6 implementation and formal trials remain pending. |

## 12. Implementation evidence note — 5 December 2026

The requirements and revision history above remain the v0.2 baseline. The
pending implementation statement in the 4 December revision row is historical.
Stage 9B now implements A6 in the local working tree based on
`26846cba314811c96cd69b8dacbbd87351cecfed`; it is not a new committed release.
The [Stage 9B record](STAGE_9B_UILESS_MCP_AGENT.md#9-implementation-and-verification-record)
and [executed test index](TEST_SPEC.md#12-executed-stage-9b-verification)
identify deterministic evidence for IR-10, AR-09, EI-08 and applicable existing
requirements. [MCP.md](MCP.md#a6-event-driven-ui-less-ai-with-mcp) documents the
actual operator contract and limitations.

This status note changes no requirement or acceptance criterion. Stage 10 must
still audit complete cross-configuration acceptance. Stage 11 must establish
the approved protocol, measurement harness and formal trials; no live-model
accuracy, usability, performance or experimental-reproducibility result is
claimed by Stage 9B software tests.
