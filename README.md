# NotesAndTasks

**A local-first notebook and task manager for research into human–AI interaction with software systems.**

NotesAndTasks is a compact experimental software platform that combines personal notes and task management in a single application. Its primary research objective is to compare different ways of interacting with the same software system, from traditional human-operated interfaces to autonomous, event-driven AI execution.

> **Project status:** Requirements and test specification stage. The application, interaction adapters, automated tests and benchmarks have not yet been implemented in this repository. The descriptions and examples below specify intended behavior, not released features or measured research results.

## Contents

- [Research objectives](#research-objectives)
- [Application functionality](#application-functionality)
- [Interaction configurations](#interaction-configurations)
- [Architecture](#architecture)
- [Data model](#data-model)
- [Example workflow](#example-workflow)
- [Autonomous execution and safety](#autonomous-execution-and-safety)
- [Experimental methodology](#experimental-methodology)
- [Technology stack](#technology-stack)
- [Documentation and repository structure](#documentation-and-repository-structure)
- [Development and testing](#development-and-testing)
- [Project roadmap](#project-roadmap)
- [Scope and open decisions](#scope-and-open-decisions)
- [License and research status](#license-and-research-status)

## Research objectives

The project investigates how the distribution of control between a human, a user interface and an AI agent affects interaction with an application.

The same application domain is deliberately kept small and understandable. Instead of comparing unrelated software products, NotesAndTasks will expose a common set of operations through five controlled interaction configurations.

The research aims to:

1. Describe and formalize alternative architectural models of interaction with software systems.
2. Investigate how operation selection and execution initiation can be delegated from a human to an AI agent.
3. Compare direct application integration with integration through the Model Context Protocol (MCP).
4. Investigate event-driven execution without a required interactive user session.
5. Measure correctness, interaction effort, execution time, repeatability and AI resource consumption under controlled conditions.

The working research hypothesis is that delegating selected control functions to an AI agent can reduce the number of required human interactions and increase operational autonomy while preserving the correctness of application operations. This hypothesis remains to be evaluated experimentally.

NotesAndTasks is intended to support a research chapter on architectural models of human and artificial intelligence interaction with software systems. The application is an experimental instrument rather than the main scientific contribution.

## Application functionality

### Notebook

The notebook will support the following operations:

| Requirement | Capability |
|---|---|
| FR-01 | Create a note with a title, optional text and tags |
| FR-02 | Edit note content, title or tags |
| FR-03 | Delete a note while preserving associated tasks |
| FR-04 | Retrieve a note by its identifier |
| FR-05 | List notes, with an option to include archived records |
| FR-06 | Search notes by literal text, with optional tag and archive filters |
| FR-07 | Add and remove tags without storing duplicates |
| FR-08 | Archive and restore notes |

### Task manager

| Requirement | Capability |
|---|---|
| FR-09 | Create a task with optional description, priority, due date and source note |
| FR-10 | Edit a task |
| FR-11 | Delete a task without changing its source note |
| FR-12 | Retrieve a task by its identifier |
| FR-13 | List tasks with status, priority and due-date filters |
| FR-14 | Search tasks by literal text |
| FR-15 | Set task priority |
| FR-16 | Set, change or remove a due date |
| FR-17 | Change task status |
| FR-18 | List overdue tasks |

### Relationships and summaries

| Requirement | Capability |
|---|---|
| FR-19 | Link or unlink a task to a note |
| FR-20 | Retrieve tasks associated with a note |
| FR-21 | Generate counts by task status and priority, including overdue tasks |

A note can have zero or more associated tasks. A task can exist independently or refer to one source note. Deleting a note removes its task references without deleting the tasks.

The AI-enabled configurations will additionally support extracting explicitly stated actionable items from notes and creating linked tasks through the same application services. In CLI and GUI configurations, the corresponding workflow is performed by the human.

## Interaction configurations

The following five configurations are defined for the experiment.

| Configuration | Initiation | Operation selection | Integration | Interactive UI required during execution |
|---|---|---|---|---|
| CLI | Human command | Human | Direct application API | Command interface; non-interactive invocation also supported |
| GUI | Human interaction | Human | Direct application API | Yes |
| Chatbot | Human natural-language request | LLM, with clarification when needed | Direct application tools | Conversational session |
| MCP-based AI | Human natural-language request | LLM, with clarification when needed | MCP tools | Human-facing host in this configuration |
| UI-less AI | System event under an enabled policy | AI agent | Direct application tools | No |

These configurations are experimental treatments, not mutually exclusive categories of software technology. MCP is a protocol, whereas CLI, GUI and conversational interfaces describe forms of interaction. Autonomy and the presence of a user interface are separate architectural properties.

### 1. Command-line interface (CLI)

The CLI represents explicit, human-directed execution of application operations. The user selects a command and supplies the required parameters.

The planned CLI will provide access to all 21 shared functional capabilities, documented arguments, meaningful error messages, non-interactive invocation and a machine-readable JSON output option.

### 2. Graphical user interface (GUI)

The GUI represents human-directed interaction through visual controls, forms and lists. The user selects operations and provides structured input through graphical elements.

The planned GUI will expose notes, tasks, search, filters, status and priority controls, linked-task navigation, validation feedback and confirmation before destructive actions.

Neither CLI nor GUI will require an LLM.

### 3. Chatbot

The experimental Chatbot is a reactive conversational interface. A human expresses an intent in natural language. An LLM interprets the request and uses direct application tools to carry out the corresponding operations.

The Chatbot will report actual operation results and request clarification when a materially ambiguous request would affect stored data. In this reference configuration, it will not use MCP.

### 4. MCP-based AI

The MCP configuration exposes application capabilities through a Model Context Protocol server. An AI host receives the user's request and invokes typed tools through MCP rather than through the direct tool integration used by the Chatbot.

This configuration makes it possible to study a change in the integration mechanism while retaining a human-initiated, LLM-mediated interaction pattern.

MCP does not itself provide a graphical or conversational interface, and using MCP does not imply autonomous behavior.

### 5. UI-less AI

UI-less AI is a working project term for an event-driven AI agent that performs authorized application operations without requiring an interactive user session at execution time.

In the reference configuration, the creation of a note produces a durable event. An enabled agent processes the event, interprets the note, and creates supported linked tasks within an explicit policy.

The reference agent will use the same direct application tools as the Chatbot. This isolates the change in initiation mechanism from a simultaneous change in the integration protocol.

A UI-less agent may be configured or monitored through an interface; the absence of a required interactive session during execution does not mean the entire application must lack a UI.

## Architecture

All five configurations will share the same domain implementation, validation rules and persistent data model.

The following diagram is a conceptual architecture derived from the requirements. It does not prescribe a finalized class structure or package layout.

```mermaid
flowchart TD
    H[Human user] --> CLI[CLI]
    H --> GUI[GUI]
    H --> CHAT[Chatbot]
    H --> HOST[MCP AI host]
    CHAT --> DT[Direct application tools]
    HOST --> MCP[MCP server]
    EVENT[Durable note-created event] --> AGENT[UI-less AI agent]
    POLICY[Explicit policy] --> AGENT
    AGENT --> DT
    CLI --> API[Common application API]
    GUI --> API
    DT --> API
    MCP --> API
    API --> CORE[Shared domain logic]
    CORE --> DB[(SQLite)]
    CORE --> EVENT
```

The planned architecture follows these principles:

- Domain rules are implemented once in the common core.
- Interaction adapters translate requests into common application operations.
- All data mutations pass through the shared service boundary and its validation rules.
- The core, CLI and GUI remain independent of AI inference.
- AI providers and clocks can be replaced for deterministic testing.
- Autonomous permissions are enforced outside the LLM.
- Persistent state and operation traces support independent verification.

The application API refers to the internal service boundary; it does not imply an HTTP API or a network service.

## Data model

### Note

| Field | Type | Meaning |
|---|---|---|
| `id` | UUID | Unique, immutable identifier |
| `title` | String | Required non-blank title |
| `content` | String | Note text, possibly empty |
| `tags` | Collection of strings | Unique normalized tags |
| `created_at` | UTC timestamp | Immutable creation time |
| `updated_at` | UTC timestamp | Last mutation time |
| `archived` | Boolean | Archive flag, false by default |

### Task

| Field | Type | Meaning |
|---|---|---|
| `id` | UUID | Unique, immutable identifier |
| `note_id` | UUID or null | Optional source note |
| `title` | String | Required non-blank title |
| `description` | String | Optional description |
| `priority` | Enum | LOW, MEDIUM or HIGH |
| `status` | Enum | TODO, IN_PROGRESS, DONE or CANCELLED |
| `due_date` | Date or null | Optional ISO 8601 calendar date |
| `created_at` | UTC timestamp | Immutable creation time |
| `updated_at` | UTC timestamp | Last mutation time |
| `completed_at` | UTC timestamp or null | Completion time when DONE |

```mermaid
erDiagram
    NOTE o|--o{ TASK : "source of"
    NOTE {
        uuid id PK
        string title
        string content
        string tags "conceptual collection"
        datetime created_at
        datetime updated_at
        boolean archived
    }
    TASK {
        uuid id PK
        uuid note_id FK "nullable"
        string title
        string description
        string priority
        string status
        date due_date "nullable"
        datetime created_at
        datetime updated_at
        datetime completed_at "nullable"
    }
```

The diagram is a logical entity model rather than a physical SQLite schema.

### Domain rules

- Task priority defaults to MEDIUM; status defaults to TODO.
- Titles and tags are trimmed; empty tags and blank titles are invalid.
- Tag uniqueness and literal text search are case-insensitive.
- A task is overdue when its due date precedes the reference date and its status is TODO or IN_PROGRESS.
- Entering DONE sets the completion timestamp; leaving DONE clears it.
- A configured local calendar timezone determines the current reference date. Experiments use an injected fixed date.
- Data mutations are transactional and preserve referential integrity.
- Default list order is creation timestamp ascending, with identifier as a tie-breaker.
- Unicode text, including Ukrainian and English, is supported.

## Example workflow

Consider the following illustrative note.

**Title:** Research article

**Content:** Review the literature by 2026-12-15. Prepare experimental results by 2026-12-20. Submit the article by 2026-12-25.

The expected task records are:

| Task | Due date | Priority | Status |
|---|---|---|---|
| Review the literature | 2026-12-15 | MEDIUM | TODO |
| Prepare experimental results | 2026-12-20 | MEDIUM | TODO |
| Submit the article | 2026-12-25 | MEDIUM | TODO |

All three tasks refer to the source note. Priority and status follow the documented defaults because the note does not explicitly specify them.

| Configuration | Intended workflow |
|---|---|
| CLI | The human reads the note, determines the three tasks and invokes the corresponding commands. |
| GUI | The human reads the note and creates the three linked tasks using graphical forms. |
| Chatbot | The human asks the chatbot to create tasks from the note; the LLM invokes direct tools. |
| MCP-based AI | The human makes the equivalent request through an AI host connected to the MCP server. |
| UI-less AI | With the policy enabled, a note-created event initiates processing and the agent creates authorized linked tasks without an additional interactive request. |

This example is a proposed demonstration of behavior. It is not a benchmark result or a record of successful execution.

## Autonomous execution and safety

Autonomous execution will be disabled by default and must be explicitly enabled through configuration.

The default enabled policy permits reading notes and tasks and creating linked tasks supported by the source note. Deletion, unrelated updates and external actions are not permitted.

The intended event lifecycle is:

1. A note creation transaction succeeds and produces a durable event with a unique identifier.
2. The agent processes an eligible event and reads the associated note.
3. The LLM proposes operations supported by the note.
4. The application validates the operations and enforces the policy independently of the LLM.
5. Authorized tasks are persisted through the common application services.
6. Execution results, policy decisions and event status are recorded.

Event replay must not duplicate completed effects. Interrupted processing must be recoverable without duplicating successfully committed tasks. The agent must support dry-run execution and bounded retry attempts.

Missing or ambiguous information must not be silently invented. Missing priorities may use the documented default, while unspecified deadlines remain unset. Ambiguities must be reported or skipped. Invalid model responses and unavailable services must not cause unauthorized mutations.

User-controlled text, including notes that contain instructions, is treated as data rather than privileged policy. Logs should avoid recording sensitive note or task content by default.

## Experimental methodology

### Controlled comparison

The experiments will use:

- One shared application implementation and equivalent initial datasets.
- A common set of domain operations.
- The same LLM version across AI configurations, equivalent applicable tool capabilities and recorded inference parameters.
- Fixed reference dates, reproducible fixtures and documented software versions.
- Independently defined expected outcomes and checks of actual persisted state.
- State restoration between trials and normalization of generated IDs and timestamps when those values are not under test.

The Chatbot and MCP-based configurations provide a comparison of direct tool integration and MCP integration under user initiation. The Chatbot and UI-less configurations provide a comparison of interactive and event-driven initiation using direct tools. These comparisons do not constitute a full factorial experimental design; conclusions must account for differences in policies, workflow scope and initiation conditions.

### Initial scenarios

| ID | Scenario | Expected outcome |
|---|---|---|
| SC-01 | Create a note | One matching note |
| SC-02 | Create a task | One matching task |
| SC-03 | Search notes | Correct result set without mutations |
| SC-04 | Change selected task priorities and statuses | Only designated tasks are updated |
| SC-05 | Extract tasks from a note | Correct linked tasks with supported dates and no invented tasks |
| SC-06 | Handle ambiguous or conflicting deadlines | Ambiguity is identified; no unsupported deadline is assigned |
| SC-07 | Produce a task summary | Counts agree with an independent calculation |
| SC-08 | Process a new-note event | Authorized tasks created without an interactive request; no duplicates on replay |

SC-01 through SC-07 apply to human-initiated configurations where appropriate. SC-08 is specific to autonomous execution; SC-05 can also be evaluated with an equivalent new-note event. Non-applicable combinations will be explicitly marked N/A.

### Evaluation metrics

| Metric | Description |
|---|---|
| Task success | Pass/fail against independently defined expected outcomes |
| Success rate | Passed trials divided by applicable trials |
| Elapsed time | Duration between documented start and end events |
| Human interactions | Commands, graphical actions or conversational turns, reported by category |
| Domain operations | Attempted and successful application service calls |
| State errors | Missing, incorrect or unintended state changes |
| LLM usage | Input/output tokens and model calls when observable |
| Autonomous decisions | Decisions delegated to an agent under a predefined inventory |
| Repeatability | Agreement of normalized outcomes across repeated trials |

Human task completion time and automated execution time must be reported separately. Simulated human actions must not be described as measured human usability data.

An optional decision-level autonomy coefficient is defined in the SRS as:

$$
K_a = \frac{N_a}{N_a + N_h}
$$

Here, $N_a$ and $N_h$ count agent and human decisions using the same predefined scenario decision inventory. The coefficient is undefined when the denominator is zero. Counting rules must be established before data collection.

No performance measurements, success rates or autonomy values are claimed at this stage.

## Technology stack

The following stack is proposed in the SRS; exact versions and implementation choices remain subject to review.

| Component | Proposed technology |
|---|---|
| Reference operating environment | Linux |
| Programming language | Python 3.11+ |
| Persistent storage | SQLite |
| CLI | argparse |
| GUI | Tkinter |
| Local LLM provider | Ollama |
| MCP integration | Python MCP SDK |
| UI-less execution | Event-driven AI agent |
| Automated testing | pytest |
| Documentation | Markdown |
| Version control | Git and GitHub |

The model checkpoint, inference configuration and dependency versions will be recorded before research trials.

## Documentation and repository structure

### Existing documents

| Document | Purpose | Status |
|---|---|---|
| [README.md](README.md) | Project overview and research context | Available |
| [SRS.md](docs/SRS.md) | Software Requirements Specification | v0.1, initial draft |
| [TEST_SPEC.md](docs/TEST_SPEC.md) | Software Test Specification and requirement traceability | v0.1, initial draft |

The SRS is the source of truth for requirements. The test specification defines planned verification cases; it does not silently extend or replace the SRS.

A separate SDD is not currently required to start implementation. A dedicated experiment specification (EXPERIMENT.md) is planned before formal data collection.

### Current repository

```text
NotesAndTasks/
├── README.md
└── docs/
    ├── SRS.md
    └── TEST_SPEC.md
```

Source modules, test directories, dependency configuration, benchmark scripts and results will be added during implementation. Their precise layout is not yet finalized.

## Development and testing

The project follows a documentation-first, specification-driven and test-driven development workflow.

1. Select an SRS requirement and its corresponding test case in TEST_SPEC.md.
2. Write a small automated test and observe the expected failure (Red).
3. Implement the minimum required functionality (Green).
4. Refactor while keeping the regression suite passing (Refactor).
5. Add boundary, negative and integration cases.

Testing will cover the common core, SQLite persistence, interaction contracts, autonomous policy enforcement, recovery after interruption and experimental instrumentation.

The default deterministic test suite will use temporary databases, fixed clocks and scripted LLM responses. Live LLM trials will be evaluated separately. A passing mock-provider test does not establish live model accuracy.

For mutation tests, an independent state oracle will inspect expected and forbidden changes rather than rely solely on the application's own reports. Failed operations must preserve domain state, apart from permitted audit or failure-event records.

The initial implementation will be accepted only when applicable mandatory deterministic tests pass, required inspections are satisfied and the autonomous execution guarantees are verified. Live LLM success rates are empirical observations, not assumed acceptance results.

### Getting started

Authorized repository users can clone the documentation using:

```bash
git clone https://github.com/konst1970/NotesAndTasks.git
cd NotesAndTasks
```

Read the SRS and test specification before beginning implementation. The repository does not yet contain a runnable application, installable Python package or executable test suite. Installation, launch and test commands will be documented once implemented.

## Project roadmap

| Phase | Deliverable | Status |
|---|---|---|
| 1 | Requirements specification | Initial draft available |
| 2 | Test specification and traceability | Initial draft available |
| 3 | Notes and tasks domain core | Planned |
| 4 | SQLite persistence and relationship verification | Planned |
| 5 | CLI and GUI adapters | Planned |
| 6 | Chatbot and MCP integration | Planned |
| 7 | Event-driven UI-less AI agent | Planned |
| 8 | Cross-configuration verification | Planned |
| 9 | Experimental protocol and benchmark execution | Planned |
| 10 | Research analysis and publication materials | Planned |

## Scope and open decisions

The first release is intended for a single local user. Multi-user collaboration, authentication services, cloud synchronization, rich-text editing, attachments, calendar integration and external notifications are outside the defined scope.

Open decisions include the exact LLM checkpoint, inference parameters, retry limits, command syntax, tool schemas, physical database schema, participant protocol, number of experimental trials and performance thresholds. Test conventions listed in TEST_SPEC.md remain subject to review.

Implementation decisions and changes to requirements should be traceable to the corresponding documentation. Repository changes must be explicitly authorized by the project owner.

## License and research status

MIT is the proposed license in SRS v0.1. No license file has been committed yet, and the project is not represented as currently released under the MIT license.

The repository is currently private. Publication of the source code, experimental datasets and research results remains a separate author decision.

**Research project:** NotesAndTasks

**Repository:** https://github.com/konst1970/NotesAndTasks
