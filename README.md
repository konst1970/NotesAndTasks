# NotesAndTasks

**A local-first notebook and task manager for research into human–AI interaction with software systems.**

NotesAndTasks is a compact experimental software platform that combines personal notes and task management in a single application. Its primary research objective is to compare different ways of interacting with the same software system, from traditional human-operated interfaces to autonomous, event-driven AI execution.

> **Project status (5 December 2026):** The shared core and all six configurations are implemented in the local working tree through Stage 9B. A6 uses actual local stdio MCP with server-side policy, transactions and recovery. See the [Stage 9B evidence record](docs/STAGE_9B_UILESS_MCP_AGENT.md#9-implementation-and-verification-record). Stage 10 cross-configuration acceptance and Stage 11 protocol/harness/formal trials remain pending. Deterministic software tests do not establish model accuracy or the research hypothesis.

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

The same application domain is deliberately kept small and understandable. NotesAndTasks exposes a common set of operations through six interaction configurations so that later experiments can compare architectural choices within one application.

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

The notebook supports the following operations:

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

The AI configurations can extract explicit actionable items and create linked tasks through the shared services. CLI and GUI users perform the corresponding interpretation themselves. Live extraction quality remains to be measured.
## Interaction configurations

The following six configurations are implemented and available for the planned experiment.

| Configuration | Initiation | Operation selection | Integration | Interactive UI required during execution |
|---|---|---|---|---|
| CLI | Human command | Human | Direct application API | Command interface; non-interactive invocation also supported |
| GUI | Human interaction | Human | Direct application API | Yes |
| Chatbot | Human natural-language request | LLM, with clarification when needed | Direct application tools | Conversational session |
| MCP-based AI | Human natural-language request | LLM, with clarification when needed | MCP tools | Human-facing host in this configuration |
| UI-less AI (A5) | System event under an enabled policy | AI agent | Direct application tools | No |
| UI-less AI + MCP (A6) | Durable event under the same enabled policy | AI agent | Local stdio MCP tools | No |

These configurations are experimental treatments, not mutually exclusive categories of software technology. MCP is a protocol, whereas CLI, GUI and conversational interfaces describe forms of interaction. Autonomy and the presence of a user interface are separate architectural properties.

### 1. Command-line interface (CLI)

The CLI represents explicit, human-directed execution of application operations. The user selects a command and supplies the required parameters.

The CLI provides all 21 shared functional capabilities, argument help, explicit errors, non-interactive invocation and optional JSON output. See [CLI usage](docs/CLI.md).

### 2. Graphical user interface (GUI)

The GUI represents human-directed interaction through visual controls, forms and lists. The user selects operations and provides structured input through graphical elements.

The Tkinter GUI exposes notes, tasks, search, filters, status and priority controls, linked-task navigation, validation feedback and confirmation before deletion. See [GUI usage](docs/GUI.md).

Neither CLI nor GUI requires an LLM.

### 3. Chatbot

The experimental Chatbot is a reactive conversational interface. A human expresses an intent in natural language. An LLM interprets the request and uses direct application tools to carry out the corresponding operations.

The Chatbot reports service results and supports clarification when a materially ambiguous request would affect stored data. Reads execute immediately; mutations require explicit human review. It uses direct tools. See [Chatbot usage](docs/CHATBOT.md).

### 4. MCP-based AI

The MCP configuration exposes application capabilities through a Model Context Protocol server. An AI host receives the user's request and invokes typed tools through MCP rather than through the direct tool integration used by the Chatbot.

This configuration makes it possible to study a change in the integration mechanism while retaining a human-initiated, LLM-mediated interaction pattern.

MCP does not itself provide a graphical or conversational interface, and using MCP does not imply autonomous behavior.

### 5. UI-less AI

UI-less AI is a working project term for an event-driven AI agent that performs authorized application operations without requiring an interactive user session at execution time.

In the reference configuration, the creation of a note produces a durable event. An enabled agent processes the event, interprets the note, and creates supported linked tasks within an explicit policy.

The reference A5 agent uses the same direct tools as the Chatbot. Comparing A3 and A5 retains the integration route, while initiation, authorization and interaction differ. See [A5 usage](docs/AGENT.md).

A UI-less agent may be configured or monitored through an interface; the absence of a required interactive session during execution does not mean the entire application must lack a UI.

### 6. UI-less AI + MCP (A6)

A6 processes the same durable events under the restricted A5 policy. Every model-driven domain read and write crosses a real local MCP connection; the dedicated server owns the event transaction and enforces authorization. Lost replies are reconciled against durable state only after the previous server is closed or fenced. There is no direct fallback. See [A6 operator instructions](docs/MCP.md#a6-event-driven-ui-less-ai-with-mcp) and the [Stage 9B record](docs/STAGE_9B_UILESS_MCP_AGENT.md).

## Architecture

All six configurations share the same domain implementation, validation rules and persistent data model.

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
    EVENT --> A6[UI-less MCP agent]
    POLICY --> A6
    A6 --> AMCP[Autonomous MCP server]
    AMCP --> API
    CLI --> API[Common application API]
    GUI --> API
    DT --> API
    MCP --> API
    API --> CORE[Shared domain logic]
    CORE --> DB[(SQLite)]
    CORE --> EVENT
```

The implementation follows these principles:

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

The Chatbot and MCP-based configurations provide a comparison of direct tool integration and MCP integration under user initiation. The Chatbot and UI-less configurations provide a comparison of interactive and event-driven initiation using direct tools. Planned A6 adds direct/MCP integration under event-driven initiation, forming a 2 x 2 AI initiation/integration layout. Authorization and interaction also vary between reactive and event-driven configurations. The six configurations do not constitute a full factorial design over all factors; conclusions must account for differences in policies, workflow scope and initiation conditions.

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

The implementation uses the following stack. Exact versions are recorded for each verification run and must be frozen separately for research trials.

| Component | Technology |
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
| [SRS.md](docs/SRS.md) | Authoritative requirements | v0.2, approved A6 extension |
| [TEST_SPEC.md](docs/TEST_SPEC.md) | Planned acceptance and executed evidence index | v0.2; research trials pending |
| [plan.md](docs/plan.md) | Stages and review gates | Implementation through 9B; 10/11 pending |
| [AGENTS.md](AGENTS.md) | TDD, persistent logging and repository rules | Mandatory |
| [CLI.md](docs/CLI.md), [GUI.md](docs/GUI.md), [CHATBOT.md](docs/CHATBOT.md) | A1–A3 operator guides | Implemented |
| [MCP.md](docs/MCP.md), [AGENT.md](docs/AGENT.md) | A4/A6 and A5 operator guides | Implemented |
| [STAGE_9B_UILESS_MCP_AGENT.md](docs/STAGE_9B_UILESS_MCP_AGENT.md) | A6 assignment and implementation evidence | Local deterministic evidence |

The SRS is the source of truth for requirements. The test specification defines planned verification cases; it does not silently extend or replace the SRS.

A separate SDD is not currently required to start implementation. A dedicated experiment specification (EXPERIMENT.md) is planned before formal data collection.

### Current repository

```text
NotesAndTasks/
├── AGENTS.md
├── README.md
├── pyproject.toml
├── src/notesandtasks/    # shared core and six adapters
├── tests/               # deterministic synthetic acceptance tests
├── docs/                # requirements, plan and operator guides
└── logs/                # ignored local development/test evidence
```

Benchmark instrumentation and an approved experimental protocol remain Stage 11 work. The existing technical report predates A6; its LaTeX/PDF is preserved as a historical five-configuration report rather than updated research evidence.

## Development and testing

The project follows a documentation-first, specification-driven and test-driven development workflow.

1. Select an SRS requirement and its corresponding test case in TEST_SPEC.md.
2. Write a small automated test and observe the expected failure (Red).
3. Implement the minimum required functionality (Green).
4. Refactor while keeping the regression suite passing (Refactor).
5. Add boundary, negative and integration cases.

Tests cover the core, SQLite persistence, interaction contracts, autonomous policy and recovery after interruption. Research measurement instrumentation remains Stage 11 work.

The deterministic suite uses temporary databases, controlled clocks and scripted providers, including actual MCP subprocesses. Live LLM trials remain separate. A passing mock-provider test does not establish live model accuracy.

For mutation tests, an independent state oracle will inspect expected and forbidden changes rather than rely solely on the application's own reports. Failed operations must preserve domain state, apart from permitted audit or failure-event records.

The initial implementation will be accepted only when applicable mandatory deterministic tests pass, required inspections are satisfied and the autonomous execution guarantees are verified. Live LLM success rates are empirical observations, not assumed acceptance results.

### Getting started

From an authorized clone, create an environment and install the required extras:

```bash
git clone https://github.com/konst1970/NotesAndTasks.git
cd NotesAndTasks
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test,mcp]'
```

For A1/A2/A3/A5 alone, `python -m pip install -e .` suffices; add `[test]` for pytest. A4 and enabled A6 require `[mcp]`. Tkinter and a display are separate operating-system prerequisites for the GUI. AI variants use an already-running loopback Ollama service and an installed local tool-capable model; the application downloads no models. Substitute its exact name for `MODEL_NAME` below.

Use an explicit database whose parent directory exists. These examples share a disposable directory; create a note before running either event agent:

```bash
demo_dir=$(mktemp -d -t notesandtasks-demo-XXXXXX)
demo_db="$demo_dir/demo.sqlite3"
python -m notesandtasks --db "$demo_db" --timezone Europe/Kyiv --json \
  note create --title 'Demo' --content 'Submit the article.'
# A1: command, no LLM
python -m notesandtasks --db "$demo_db" --timezone Europe/Kyiv --json note list
# A2: graphical window, no LLM
python -m notesandtasks.gui --db "$demo_db" --timezone Europe/Kyiv
# A3: interactive direct-tool conversation
python -m notesandtasks.chatbot --db "$demo_db" --timezone Europe/Kyiv --model MODEL_NAME
# A4: interactive MCP conversation; the host starts its stdio server
python -m notesandtasks.mcp_host --db "$demo_db" --timezone Europe/Kyiv --model MODEL_NAME
# A5: explicitly enabled, one event pass using direct tools
python -m notesandtasks.agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --dry-run --model MODEL_NAME --json
# A6: explicitly enabled, one event pass using real stdio MCP
python -m notesandtasks.mcp_agent --db "$demo_db" --timezone Europe/Kyiv \
  --enable --dry-run --model MODEL_NAME --json
```

A3/A4 display `You>` in their own terminal; enter requests there. They require approval of proposed mutations. A5/A6 read no interactive input and exit after one pass. Omitting `--enable` returns `DISABLED` without opening storage or starting inference/MCP. The two agent examples preview only; remove `--dry-run` to allow supported linked-task creation. Use separate restored fixtures for comparisons; see the [disposable A6 walkthrough](docs/MCP.md#disposable-a6-walkthrough).

Run deterministic checks in the installed test/MCP environment:

```bash
python -m pytest -q
```

GUI acceptance needs Tkinter and a real or virtual display. Without them GUI tests explicitly skip; skips do not prove GUI acceptance. Stage 9B verification used a real Xvfb server. The [execution index](docs/TEST_SPEC.md#12-executed-stage-9b-verification) identifies actual counts, logs and limitations. Development and test logs are retained locally under `logs/`, excluded from Git.

## Project roadmap

| Implementation stage | Deliverable | Status |
|---|---|---|
| 1–4 | Setup, shared notes/tasks, SQLite and relationships | Implemented |
| 5–6 | CLI and GUI | Implemented |
| 7–8 | Direct Chatbot and human-initiated MCP | Implemented |
| 9 | Direct event-driven agent A5 | Implemented |
| 9B | Event-driven MCP agent A6 | Implemented; local verification record linked above |
| 10 | Cross-configuration acceptance audit and remaining guarantees | Awaiting owner authorization |
| 11 | Harness, approved protocol, formal trials and analysis | Pending; no formal data collected in 9B |

## Scope and open decisions

The first release is intended for a single local user. Multi-user collaboration, authentication services, cloud synchronization, rich-text editing, attachments, calendar integration and external notifications are outside the defined scope.

Implemented command/tool contracts, persistent retry bounds and storage conventions are described in the operator guides and development log. Research decisions remain open: exact LLM checkpoint and settings, participant protocol, trial counts, semantic evaluation and any performance thresholds. Additional changes to requirements or test conventions require approval.

Implementation decisions and changes to requirements should be traceable to the corresponding documentation. Repository changes must be explicitly authorized by the project owner.

## License and research status

MIT remains a proposed license in the SRS; this documentation does not adopt a license or authorize a release.

Publication of source code, experimental datasets and research results remains a separate owner decision. Local development evidence is not automatically published with the source.

**Research project:** NotesAndTasks

**Repository:** https://github.com/konst1970/NotesAndTasks
