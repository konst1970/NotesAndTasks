# GUI usage

The Tkinter interface uses the same local database and services as the CLI. It requires Python 3.11+, Tkinter and a graphical display. It requires no LLM or network service.

From the installed development checkout, launch it with an explicit database path and calendar timezone:

```bash
.venv/bin/python -m notesandtasks.gui --db ./example.sqlite3 --timezone Europe/Kyiv
```

The database file is created if necessary; its parent directory must exist. Use the same path in the CLI to access the same records. The timezone determines today's date for task calculations. `--help` describes the arguments without opening a window. Invalid configuration exits with status 2; display or storage startup failures exit with status 1.

Tkinter is provided by the operating system rather than pip. On Debian, it is supplied by `python3-tk` and the matching `python3.X-tk` package. The development verification used Python 3.13.5, Tcl/Tk 8.6.16 and a real Linux display. The local test environment required the matching Debian Tkinter files in the virtual environment because Tkinter was initially absent.

## Notes tab

- **List notes** lists active notes in ascending creation order, then UUID. Enable **Include archived notes** to include archived records.
- **Search** uses the search text and optional tag filter. Search is literal and case-insensitive; `%` and `_` have no wildcard meaning.
- Select a row to load its title, content, tags, identifier and timestamps.
- **New note** clears the editor. Enter a title and optional content. Enter each initial tag and choose **Add tag**, then choose **Create note**. Tags are normalized and validated when the note is created.
- **Save note** updates the loaded note's title, content and displayed tags. Empty content clears the content. A title must contain non-whitespace text.
- For an existing note, **Add tag** and **Remove tag** immediately apply the entered tag through the shared service. Tag identity is case-insensitive. For a new draft, **Remove tag** removes the selected item from the draft tag list.
- **Archive** and **Restore** change archive state. **Delete note…** opens a Yes/No confirmation. Deleting a note preserves linked tasks and clears their source-note references.
- **Show linked tasks** opens the Tasks tab with the loaded note's tasks.

The identifier at the start of **ID / timestamps** can be copied into a task's source-note field. After searching or archiving, the editor may retain the loaded record even when its row is outside the current list. Use **New note** to start a blank draft.

## Tasks tab

The left panel contains queries and results; the right panel contains the task editor.

- **List all** retrieves all tasks. **Filter** applies the status, priority and due-date bounds together. Blank filters mean unrestricted; date endpoints are inclusive, and a date filter excludes tasks without deadlines.
- **Search** searches title and description using only its text field.
- Select a row to load the complete task, including source UUID, dates and timestamps.
- **New task** clears the editor and selects the core creation defaults. Enter a title and optional description, priority, deadline and source-note UUID, then choose **Create task**. New tasks start in `TODO`; the Status field applies to subsequent updates.
- **Save task** updates title, description, priority, status and deadline together. It preserves the source link. An empty description clears it; a blank deadline clears the deadline.
- **Set priority**, **Set status** and **Set/clear deadline** change only the corresponding field of the loaded task.
- **Link/relink note** applies the source UUID field and replaces any prior source note. **Unlink note** clears the relationship. These buttons act separately from **Save task**.
- **Open source note** opens the linked note in the Notes tab, including an archived source. A task without a source produces visible feedback.
- **Delete task…** asks for confirmation. The source note is preserved.
- **Overdue** and **Summary** use the optional reference date; leave it blank to use today in the configured timezone. Summary shows counts by status and priority plus the overdue count.

Dates use `YYYY-MM-DD`. Priorities are `LOW`, `MEDIUM`, `HIGH`; statuses are `TODO`, `IN_PROGRESS`, `DONE`, `CANCELLED`. A task is overdue when its deadline is strictly before the reference date and it is in `TODO` or `IN_PROGRESS`. The core manages UTC timestamps and completion timestamps.

## Feedback and verification

The status line below the tabs reports validation, missing-record and storage/audit errors. Failed mutations preserve domain state. Each executed service call records configuration `GUI`, a correlation identifier and operation metadata; audit records omit note/task contents by default.

Successful edits refresh the relevant list using **List notes** or **List all**. Reapply **Search** or **Filter** to return to a restricted result set. The summary is a snapshot calculated when **Summary** is pressed.

A refresh can fail after a save has committed. After a storage/audit error, refresh and check the saved record before retrying a creation.

The GUI tests invoke real Tk widgets on temporary synthetic databases, compare stored state independently, and exercise the real deletion dialog. They are automated acceptance checks, not measurements of human usability.

```bash
.venv/bin/python -m pytest tests/test_gui.py tests/test_gui_equivalence.py tests/test_gui_launch.py -q
.venv/bin/python -m pytest -q
```

The first two GUI test files require Tkinter and display access. They explicitly skip when either is unavailable; such skips do not establish GUI acceptance. `test_gui_launch.py` checks help and the explicit no-display startup error. The ordinary core and CLI tests remain usable without a display.
