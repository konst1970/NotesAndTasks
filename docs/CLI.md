# CLI usage

The CLI runs locally without a display or an LLM. It uses the shared notes and tasks services and SQLite storage.

## Installation and invocation

In the project's existing development environment, install the current checkout:

```bash
.venv/bin/python -m pip install --no-cache-dir --no-build-isolation --no-index -e .
.venv/bin/notesandtasks --help
```

This offline installation requires the build dependencies to be present already. The CLI has no third-party runtime dependencies. Python 3.11 or newer is required.

The installed executable and module invocation provide the same commands:

```text
notesandtasks --db PATH --timezone TIMEZONE [--json] [--correlation-id UUID] note ACTION ...
python -m notesandtasks --db PATH --timezone TIMEZONE [--json] [--correlation-id UUID] task ACTION ...
```

Place global options before `note` or `task`. Both entities work with either invocation. `--db` explicitly selects a SQLite file; its parent directory must exist. The file is initialized when a service first opens it. There is no default database path. `--timezone` is required and selects the calendar timezone used by task operations, for example `Europe/Kyiv` or `UTC`.

Append `--help` to an entity or action to inspect its arguments. Help is always text and does not open the database. Commands do not prompt for input.

In the tables below, square brackets mark optional arguments. Replace `NOTE_ID` and `TASK_ID` with actual UUIDs returned by creation commands. Quote text containing spaces. Dates must use `YYYY-MM-DD`; priorities and statuses use the uppercase values shown below.

## Notes

Each action below follows `note`:

| Action and arguments | Behavior |
|---|---|
| `create --title TEXT [--content TEXT] [--tag TAG ...]` | Create a note. Repeat `--tag` for multiple tags. |
| `update NOTE_ID [--title TEXT] [--content TEXT] [--tag TAG ... \| --clear-tags]` | Change supplied fields. Tags supplied here replace the complete tag set. |
| `get NOTE_ID` | Retrieve one note, including an archived note. |
| `delete NOTE_ID` | Delete the note; preserve its tasks, clear their source-note references and advance their update timestamps. |
| `list [--include-archived]` | List active notes, optionally including archived notes. |
| `search TEXT [--tag TAG] [--include-archived]` | Case-insensitive literal search across title and content, with optional tag/archive filters. |
| `tag-add NOTE_ID TAG` | Add a tag without duplicates. |
| `tag-remove NOTE_ID TAG` | Remove a tag by case-insensitive identity. |
| `archive NOTE_ID` | Archive a note. |
| `restore NOTE_ID` | Restore an archived note. |

Titles must contain non-whitespace text. Content defaults to an empty string. Set `--content ""` to clear it. Tags are trimmed, casefolded, unique and returned in sorted order. An empty search string matches all notes allowed by its filters. Lists use ascending creation time with UUID as a tie-breaker.

## Tasks

Each action below follows `task`:

| Action and arguments | Behavior |
|---|---|
| `create --title TEXT [--description TEXT] [--priority PRIORITY] [--due-date DATE] [--note-id NOTE_ID]` | Create a task, optionally linked to an existing note. |
| `update TASK_ID [--title TEXT] [--description TEXT] [--priority PRIORITY] [--status STATUS] [--due-date DATE \| --clear-due-date]` | Change only supplied fields. |
| `get TASK_ID` | Retrieve one task. |
| `delete TASK_ID` | Delete the task and preserve its source note. |
| `list [--status STATUS] [--priority PRIORITY] [--due-from DATE] [--due-to DATE]` | List tasks matching every supplied filter. Both date endpoints are inclusive. |
| `search TEXT` | Case-insensitive literal search across title and description. |
| `priority TASK_ID PRIORITY` | Set priority. |
| `status TASK_ID STATUS` | Set status. |
| `due-date TASK_ID (--date DATE \| --clear)` | Set, replace or remove a deadline. Choose exactly one option. |
| `link TASK_ID NOTE_ID` | Set the source note, replacing a previous source if present. |
| `unlink TASK_ID` | Clear the source-note reference. |
| `for-note NOTE_ID` | Retrieve tasks linked to an existing note. |
| `overdue [--reference-date DATE]` | List overdue tasks relative to the supplied date or today in the configured timezone. |
| `summary [--reference-date DATE]` | Return counts by status and priority, plus the overdue count. |

Accepted priorities: `LOW`, `MEDIUM`, `HIGH`. Accepted statuses: `TODO`, `IN_PROGRESS`, `DONE`, `CANCELLED`.

New tasks use `TODO`, `MEDIUM`, an empty description, no deadline and no source note unless optional creation arguments specify otherwise. Titles must contain non-whitespace text. Set `--description ""` to clear a description. A due-date filter excludes tasks without a due date. A task is overdue when its due date is strictly earlier than the reference date and its status is `TODO` or `IN_PROGRESS`.

Entering `DONE` sets the completion timestamp. Repeating `DONE` preserves that timestamp; leaving `DONE` clears it. Stored timestamps are UTC. Date-only deadlines have no time component.

## Output and errors

The default output is readable labeled fields on stdout. Empty lists print `No results.` Human-readable errors go to stderr.

With `--json`, stdout contains one JSON object, and stderr is empty for handled command errors. Successful results have the form:

```json
{"ok": true, "result": {"id": "00000000-0000-0000-0000-000000000001"}}
```

The result depends on the action: creation, retrieval and mutation return the complete record; deletion returns its identifier; queries return arrays; summary returns `by_status`, `by_priority` and `overdue`. The example above illustrates an identifier-only deletion result. UUIDs are strings, dates and timestamps use ISO format, tags are arrays, and absent optional values are JSON `null`.

Handled errors have the form:

```json
{"ok": false, "error": {"code": "INVALID_ARGUMENT", "message": "title must be a non-blank string"}}
```

| Exit status | Meaning | JSON error code |
|---|---|---|
| `0` | Success, including help | None |
| `2` | Invalid command, argument or domain input | `INVALID_ARGUMENT` |
| `3` | A required note or task does not exist | `NOT_FOUND` |
| `1` | Storage or audit failure | `OPERATIONAL_ERROR` or `AUDIT_ERROR` |

Invalid domain input and failed operations preserve domain state. Executed service calls retain runtime audit metadata, including configuration `CLI` and a generated correlation UUID. Supply `--correlation-id UUID` to associate a call with a caller trace. Argument parsing failures occur before a service call.

## Examples

After activating the development environment, create a note and a task:

```bash
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv --json note create --title "Project idea" --content "Compare interaction models" --tag research
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv --json task create --title "Write report" --priority HIGH --due-date 2026-12-15
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv note search review
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv --json task summary --reference-date 2026-12-10
```

Use the actual returned identifiers for subsequent commands:

```text
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv task link TASK_ID NOTE_ID
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv task status TASK_ID DONE
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv task due-date TASK_ID --clear
notesandtasks --db ./example.sqlite3 --timezone Europe/Kyiv note update NOTE_ID --clear-tags
```

For a literal positional search beginning with a hyphen, use the end-of-options marker, for example `note search -- --json`. For an option value beginning with a hyphen, use the equals form, such as `--content=--json`.

Run the deterministic tests from the repository root:

```bash
.venv/bin/python -m pytest -q
```
