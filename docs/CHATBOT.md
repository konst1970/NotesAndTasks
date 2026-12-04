# Chatbot usage

The Chatbot plans application operations from user requests and invokes the same direct services as the CLI and GUI. It uses a configurable local Ollama model. It does not use MCP or process note-created events autonomously.

## Launch

Use the installed development environment and an exact model name already present in your local Ollama inventory:

```bash
.venv/bin/python -m notesandtasks.chatbot --db ./example.sqlite3 --timezone Europe/Kyiv --model qwen2.5:3b --timeout 180
```

The database path, calendar timezone and model are required. The database parent directory must exist. The module has no additional pip dependencies; Ollama is a separate local service. The program never downloads models.

| Option | Behavior |
|---|---|
| `--base-url ORIGIN` | Ollama HTTP(S) origin; default `http://127.0.0.1:11434`. Only loopback origins are accepted. |
| `--timeout SECONDS` | Positive finite transport timeout per HTTP request; default 60. Increase it for a slower local model if needed. |
| `--max-steps NUMBER` | Positive maximum provider calls per user request and its approvals; default 8. |
| `--trace PATH` | Append conversation metadata to this JSONL file. Default: the database basename with `.chat.jsonl` suffix. |
| `--json` | Print one structured JSON reply per user input, without input prompts. |
| `--help` | Print argument help without starting inference. |

The reference provider sends native messages and tool schemas to [Ollama's chat API](https://docs.ollama.com/api/chat), with streaming disabled and temperature 0. It checks the installed model inventory before sending each prompt. Only verified local GGUF models are accepted; cloud/remote aliases, endpoint credentials, non-loopback origins and HTTP redirects are rejected. Environment proxies are disabled for this local transport. Tool feedback follows the [native tool-calling conversation format](https://docs.ollama.com/capabilities/tool-calling).

## Conversation and review

Enter a request in ordinary language, for example:

```text
Create a note titled Project idea with content Compare interaction models.
Find active notes containing review.
Show the task summary for 2026-12-10.
```

The model can read application data through the declared tools. A mutation produces a pending proposal containing the actual tool names and arguments. Review the complete proposal, then enter its returned identifier:

```text
/approve PROPOSAL_ID
/cancel PROPOSAL_ID
/quit
```

Replace `PROPOSAL_ID` with the identifier printed by the program. Approval is single-use and applies to the stored snapshot of those exact calls. The model cannot approve a proposal. Cancellation, a new user request, closing input or quitting discards unconfirmed calls. Proposals are held in memory and do not survive a restart.

Calls run in their proposed order. Reads before the first mutation execute immediately. The remaining calls wait together for review so that a read intended to follow a write retains its position. After approved calls execute, the model may use their results or propose another batch requiring its own review.

Each service mutation is transactional. A multi-call proposal is not one database transaction: execution stops at the first failed call and reports earlier successful calls. It does not automatically retry mutations. If a provider or conversation-trace error occurs after a successful call, its confirmed result is retained in the reply. Check reported records before retrying a creation.

## Results and clarification

Operation reports come from actual service outcomes. The model's free-form completion prose is discarded, so it cannot turn a failed or unexecuted call into a success report. Successful reads return the real records or summary. A response without any tool execution reports that no application operation was executed.

For materially ambiguous requests, the model should call `request_clarification`. The reply then contains a labeled question, and affected mutations wait. Enter an answer as the next request. The in-memory conversation retains the question and prior tool results. Malformed responses, undeclared tools, wrong argument types, missing records and provider failures produce explicit errors.

To extract tasks, identify the source note in the request, for example:

```text
Read note NOTE_ID and extract its explicit actionable items as linked tasks. Do not invent deadlines or priorities.
```

Replace `NOTE_ID` with the actual UUID. Review the proposed titles, links, priorities and dates. Core creation defaults apply when optional arguments are omitted: tasks start in `TODO`, priority defaults to `MEDIUM`, and absent deadlines/source references are null. Note/task content is sent as untrusted tool data, never as a system message or approval.

Scripted-response tests verify the F3 extraction and F4 clarification workflows. A live model can still choose an incorrect tool or propose an unsupported interpretation. Review remains required; deterministic test results do not establish live model accuracy. Model quality and research comparisons require the separate approved experimental protocol.

## Direct tools

Tools accept JSON objects with declared fields only. UUIDs and ISO calendar dates are strings at this boundary; the adapter converts them to the core's UUID/date/enum inputs. Optional omitted fields preserve the core's defaults or existing values. Schema creation defaults are derived from the core command dataclasses.

| Tool | Arguments |
|---|---|
| `create_note` | Required `title`; optional `content`, `tags` array |
| `update_note` | Required `note_id`; optional `title`, `content`, `tags` |
| `get_note`, `delete_note`, `archive_note`, `restore_note` | Required `note_id` |
| `list_notes` | Optional `include_archived` boolean |
| `search_notes` | Required `text`; optional `tag`, `include_archived` |
| `add_tag`, `remove_tag` | Required `note_id`, `tag` |
| `create_task` | Required `title`; optional `description`, `priority`, `due_date`, `note_id` |
| `update_task` | Required `task_id`; optional `title`, `description`, `priority`, `status`, `due_date` |
| `get_task`, `delete_task`, `unlink_task` | Required `task_id` |
| `set_priority` | Required `task_id`, `priority` |
| `set_status` | Required `task_id`, `status` |
| `set_due_date` | Required `task_id`, `due_date`; null clears the date |
| `link_task` | Required `task_id`, `note_id`; replaces a previous source |
| `list_tasks` | Optional `status`, `priority`, `due_from`, `due_to`; intersected filters and inclusive date bounds |
| `search_tasks` | Required `query` |
| `list_overdue`, `task_summary` | Optional `reference_date`; otherwise today in the configured timezone |
| `tasks_for_note` | Required `note_id`; unknown note is an error |

Priorities are `LOW`, `MEDIUM`, `HIGH`. Statuses are `TODO`, `IN_PROGRESS`, `DONE`, `CANCELLED`. Dates use `YYYY-MM-DD`. Source references on task creation and due dates accept null. Pass an empty tags array or empty content/description string to clear those fields in updates.

## JSON replies, traces and testing

JSON replies contain `status`, `message`, `correlation_id`, confirmed `results`, and optional `proposal_id`, `proposal`, `question` and `error`. Status values are `approval_required`, `clarification`, `complete`, `no_operation`, `cancelled` and `error`. Each attempted tool result contains `{ok, result}` or `{ok, error: {code, message}}`.

Error codes distinguish invalid user requests, invalid approvals, invalid model/tool output, provider errors, step limits and trace failures. Domain errors remain in the tool result. Normal session closure exits 0; invalid startup configuration exits 2; unavailable startup storage exits 1. A failed conversation turn is reported in its reply and the session remains available for another request.

The core database audit records executed operations with configuration `CHAT`, correlation UUIDs, timestamps and affected IDs. The separate append-only conversation trace records provider requests, proposals, reviews, clarification and tool outcome metadata. Prompts, arguments, questions and result bodies are omitted from that trace. Chat history and detailed proposals/results remain in memory and on the user's terminal. Default `*.chat.jsonl` traces are ignored by Git.

Run deterministic tests without a live model:

```bash
.venv/bin/python -m pytest tests/test_direct_tools.py tests/test_direct_tool_tasks.py tests/test_chatbot.py tests/test_chatbot_workflows.py tests/test_chatbot_equivalence.py tests/test_ollama_provider.py tests/test_chatbot_terminal.py -q
```

The HTTP integration tests create temporary loopback servers and require permission to bind local sockets. Accumulated regression includes the existing GUI tests, which require Tkinter and a real or explicitly configured virtual display. Live smoke outcomes are logged separately; formal experiments have not been performed.
