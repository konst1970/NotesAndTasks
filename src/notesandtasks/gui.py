"""Tkinter adapter; business rules and persistence belong to shared services."""

import tkinter as tk
from datetime import date
from tkinter import ttk, messagebox
from sqlite3 import Error as DatabaseError
from uuid import UUID

from .audit import AuditError, OperationContext, operation_context
from .common import ValidationError
from .notes import CreateNote, UpdateNote, NotFoundError as NoteNotFound
from .tasks import CreateTask, UpdateTask, Priority, Status, NotFoundError as TaskNotFound


class App(ttk.Frame):
    """One local window. The caller owns the injected services and Tk root."""

    def __init__(self, root, notes, tasks):
        super().__init__(root, padding=12)
        self.pack(fill="both", expand=True)
        root.title("NotesAndTasks")
        root.geometry("1100x850")
        self.notes, self.tasks = notes, tasks
        self.widgets = {}
        self.note_id = None
        self.task_id = None
        self.confirm = lambda title, text: messagebox.askyesno(title, text, parent=root)
        self.message = tk.StringVar()
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        self.note_page = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(self.note_page, text="Notes")
        self._notes()
        self.task_page = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(self.task_page, text="Tasks")
        self._tasks()
        ttk.Label(self, textvariable=self.message, wraplength=1000).pack(fill="x", pady=8)
        self._run(self._note_list)
        self._run(self._task_list)

    def _entry(self, parent, name, label, values=None, multiline=False):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label, width=24).pack(side="left", anchor="n")
        if multiline:
            widget = tk.Text(row, height=5, wrap="word")
        elif values is not None:
            widget = ttk.Combobox(row, values=values, state="readonly")
        else:
            widget = ttk.Entry(row)
        widget.pack(side="left", fill="x", expand=True)
        self.widgets[name] = widget
        return widget

    def _buttons(self, parent, actions):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        for name, label, callback in actions:
            button = ttk.Button(row, text=label, command=lambda fn=callback: self._run(fn))
            button.pack(side="left", padx=2)
            self.widgets[name] = button

    def _tree(self, parent, name, columns, callback):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=6, selectmode="browse")
        for column in columns:
            tree.heading(column, text=column.replace("_", " ").title())
            tree.column(column, width=150)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        tree.bind("<<TreeviewSelect>>", lambda event: self._run(callback))
        self.widgets[name] = tree

    def _get(self, name):
        widget = self.widgets[name]
        return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else widget.get()

    def _set(self, name, value):
        widget = self.widgets[name]
        if isinstance(widget, tk.Text):
            widget.delete("1.0", "end")
            widget.insert("1.0", value)
        elif isinstance(widget, ttk.Combobox):
            widget.set(value)
        else:
            widget.delete(0, "end")
            widget.insert(0, value)

    def _run(self, action):
        try:
            with operation_context(OperationContext(configuration="GUI")):
                action()
            self.message.set("Ready")
        except (ValidationError, NoteNotFound, TaskNotFound, ValueError) as error:
            self.message.set(f"Error: {error}")
        except (DatabaseError, OSError, AuditError):
            self.message.set("Error: local storage or audit operation failed. Refresh before retrying to check the saved state.")

    def _fill(self, name, records, values):
        tree = self.widgets[name]
        tree.delete(*tree.get_children())
        for record in records:
            tree.insert("", "end", iid=str(record.id), values=values(record))

    def _notes(self):
        page = self.note_page
        self._entry(page, "note.query", "Search title/content")
        self._entry(page, "note.filter-tag", "Filter tag (optional)")
        self.include_archived = tk.BooleanVar(value=False)
        check = ttk.Checkbutton(page, text="Include archived notes", variable=self.include_archived)
        check.pack(anchor="w")
        self.widgets["note.include-archived"] = check
        self._buttons(page, [("note.refresh", "List notes", self._note_list),
                             ("note.search", "Search", self._note_search),
                             ("note.new", "New note", self._note_new)])
        self._tree(page, "note.list", ("title", "tags", "archived"), self._note_select)
        self._entry(page, "note.title", "Title")
        self._entry(page, "note.content", "Content", multiline=True)
        self.widgets["note.tags"] = tk.Listbox(page, height=3)
        self.widgets["note.tags"].pack(fill="x")
        self._entry(page, "note.tag", "Tag to add/remove")
        self._buttons(page, [("note.tag-add", "Add tag", lambda: self._note_tag(True)),
                             ("note.tag-remove", "Remove tag", lambda: self._note_tag(False))])
        self._buttons(page, [("note.create", "Create note", self._note_create),
                             ("note.save", "Save note", self._note_save),
                             ("note.archive", "Archive", lambda: self._note_archive(True)),
                             ("note.restore", "Restore", lambda: self._note_archive(False)),
                             ("note.delete", "Delete note…", self._note_delete)])
        self._buttons(page, [("note.tasks", "Show linked tasks", self._linked_tasks)])
        self._entry(page, "note.details", "ID / timestamps")

    def _note_list(self):
        self._note_rows(self.notes.list_notes(include_archived=self.include_archived.get()))

    def _note_search(self):
        self._note_rows(self.notes.search_notes(self._get("note.query"), tag=self._get("note.filter-tag") or None,
                                              include_archived=self.include_archived.get()))

    def _note_rows(self, records):
        self._fill("note.list", records, lambda note: (note.title, ", ".join(note.tags), str(note.archived)))

    def _note_new(self):
        self.note_id = None
        for name in ("note.title", "note.content", "note.tag", "note.details"):
            self._set(name, "")
        self.widgets["note.tags"].delete(0, "end")
        self.widgets["note.list"].selection_remove(*self.widgets["note.list"].selection())

    def _note_select(self):
        selected = self.widgets["note.list"].selection()
        if selected:
            self._show_note(self.notes.get_note(UUID(selected[0])))

    def _show_note(self, note):
        self.note_id = note.id
        self._set("note.title", note.title)
        self._set("note.content", note.content)
        self._set("note.details", f"{note.id} | Created {note.created_at.isoformat()} | Updated {note.updated_at.isoformat()}")
        self.widgets["note.tags"].delete(0, "end")
        for tag in note.tags:
            self.widgets["note.tags"].insert("end", tag)

    def _required_note(self):
        if self.note_id is None:
            raise ValidationError("Select a note first.")
        return self.note_id

    def _note_create(self):
        note = self.notes.create_note(CreateNote(title=self._get("note.title"), content=self._get("note.content"),
                                                tags=self.widgets["note.tags"].get(0, "end")))
        self._note_list()
        self._show_note(note)

    def _note_save(self):
        note = self.notes.update_note(self._required_note(), UpdateNote(title=self._get("note.title"),
                                        content=self._get("note.content"), tags=self.widgets["note.tags"].get(0, "end")))
        self._note_list()
        self._show_note(note)

    def _note_tag(self, add):
        tag = self._get("note.tag")
        if self.note_id is None:
            if add:
                self.widgets["note.tags"].insert("end", tag)
            else:
                selected = self.widgets["note.tags"].curselection()
                if selected:
                    self.widgets["note.tags"].delete(selected[0])
        else:
            method = self.notes.add_tag if add else self.notes.remove_tag
            note = method(self.note_id, tag)
            self._note_list()
            self._show_note(note)

    def _note_archive(self, archive):
        method = self.notes.archive_note if archive else self.notes.restore_note
        note = method(self._required_note())
        self._note_list()
        self._show_note(note)

    def _note_delete(self):
        identifier = self._required_note()
        if self.confirm("Delete note?", "Permanently delete this note? Linked tasks will be preserved."):
            self.notes.delete_note(identifier)
            self._note_new()
            self._note_list()

    def _tasks(self):
        panels = ttk.Panedwindow(self.task_page, orient="horizontal")
        panels.pack(fill="both", expand=True)
        listing, editor = ttk.Frame(panels, padding=4), ttk.Frame(panels, padding=4)
        panels.add(listing, weight=1)
        panels.add(editor, weight=1)
        self._entry(listing, "task.query", "Search text")
        self._entry(listing, "task.filter-status", "Status (blank = all)", ["", *(v.value for v in Status)])
        self._entry(listing, "task.filter-priority", "Priority (blank = all)", ["", *(v.value for v in Priority)])
        self._entry(listing, "task.due-from", "Due from YYYY-MM-DD")
        self._entry(listing, "task.due-to", "Due to YYYY-MM-DD")
        self._buttons(listing, [("task.refresh", "List all", self._task_list),
                                ("task.filter", "Filter", self._task_filter),
                                ("task.search", "Search", self._task_search)])
        self._tree(listing, "task.list", ("title", "status", "priority", "due_date"), self._task_select)
        self._entry(listing, "task.reference-date", "Reference date (optional)")
        self._buttons(listing, [("task.overdue", "Overdue", self._task_overdue),
                                ("task.summary", "Summary", self._task_summary)])
        self._entry(listing, "task.summary-result", "Summary", multiline=True)
        self._entry(editor, "task.title", "Title")
        self._entry(editor, "task.description", "Description", multiline=True)
        self._entry(editor, "task.priority", "Priority", [v.value for v in Priority])
        self._entry(editor, "task.status", "Status", [v.value for v in Status])
        self._entry(editor, "task.due-date", "Due date (blank clears)")
        self._entry(editor, "task.note-id", "Source note UUID")
        self._buttons(editor, [("task.new", "New task", self._task_new),
                               ("task.create", "Create task", self._task_create),
                               ("task.save", "Save task", self._task_save)])
        self._buttons(editor, [("task.apply-priority", "Set priority", self._task_priority),
                               ("task.apply-status", "Set status", self._task_status)])
        self._buttons(editor, [("task.apply-due-date", "Set/clear deadline", self._task_due),
                               ("task.delete", "Delete task…", self._task_delete)])
        self._buttons(editor, [("task.link", "Link/relink note", self._task_link),
                               ("task.unlink", "Unlink note", self._task_unlink),
                               ("task.source", "Open source note", self._task_source)])
        self._entry(editor, "task.details", "ID / timestamps", multiline=True)
        self._task_new()

    @staticmethod
    def _date(value):
        if not value:
            return None
        try:
            result = date.fromisoformat(value)
            if result.isoformat() != value:
                raise ValueError()
            return result
        except ValueError as error:
            raise ValidationError("Use a calendar date in YYYY-MM-DD format.") from error

    def _task_rows(self, tasks):
        self._fill("task.list", tasks, lambda task: (task.title, task.status.value, task.priority.value,
                                                     task.due_date.isoformat() if task.due_date else ""))

    def _task_list(self):
        self._task_rows(self.tasks.list_tasks())

    def _task_filter(self):
        status, priority = self._get("task.filter-status"), self._get("task.filter-priority")
        self._task_rows(self.tasks.list_tasks(status=Status(status) if status else None,
            priority=Priority(priority) if priority else None, due_from=self._date(self._get("task.due-from")),
            due_to=self._date(self._get("task.due-to"))))

    def _task_search(self):
        self._task_rows(self.tasks.search_tasks(self._get("task.query")))

    def _task_overdue(self):
        self._task_rows(self.tasks.list_overdue(self._date(self._get("task.reference-date"))))

    def _task_summary(self):
        summary = self.tasks.task_summary(self._date(self._get("task.reference-date")))
        lines = [f"{key.value}: {value}" for counts in (summary.by_status, summary.by_priority)
                 for key, value in counts.items()]
        self._set("task.summary-result", "\n".join([*lines, f"Overdue: {summary.overdue}"]))

    def _task_new(self):
        self.task_id = None
        for name in ("title", "description", "due-date", "note-id", "details"):
            self._set("task." + name, "")
        self._set("task.priority", CreateTask().priority.value)
        self._set("task.status", Status.TODO.value)
        self.widgets["task.list"].selection_remove(*self.widgets["task.list"].selection())

    def _task_select(self):
        selected = self.widgets["task.list"].selection()
        if selected:
            self._show_task(self.tasks.get_task(UUID(selected[0])))

    def _show_task(self, task):
        self.task_id = task.id
        for name, value in (("title", task.title), ("description", task.description),
                            ("priority", task.priority.value), ("status", task.status.value),
                            ("due-date", task.due_date.isoformat() if task.due_date else ""),
                            ("note-id", str(task.note_id) if task.note_id else "")):
            self._set("task." + name, value)
        self._set("task.details", f"{task.id}\nCreated {task.created_at.isoformat()}\nUpdated {task.updated_at.isoformat()}\nCompleted {task.completed_at.isoformat() if task.completed_at else 'none'}")

    def _required_task(self):
        if self.task_id is None:
            raise ValidationError("Select a task first.")
        return self.task_id

    def _task_changed(self, task):
        self._task_list()
        self._show_task(task)

    def _task_create(self):
        source = self._get("task.note-id")
        self._task_changed(self.tasks.create_task(CreateTask(title=self._get("task.title"),
            description=self._get("task.description"), priority=Priority(self._get("task.priority")),
            due_date=self._date(self._get("task.due-date")), note_id=UUID(source) if source else None)))

    def _task_save(self):
        self._task_changed(self.tasks.update_task(self._required_task(), UpdateTask(title=self._get("task.title"),
            description=self._get("task.description"), priority=Priority(self._get("task.priority")),
            status=Status(self._get("task.status")), due_date=self._date(self._get("task.due-date")))))

    def _task_priority(self):
        self._task_changed(self.tasks.set_priority(self._required_task(), Priority(self._get("task.priority"))))

    def _task_status(self):
        self._task_changed(self.tasks.set_status(self._required_task(), Status(self._get("task.status"))))

    def _task_due(self):
        self._task_changed(self.tasks.set_due_date(self._required_task(), self._date(self._get("task.due-date"))))

    def _task_link(self):
        self._task_changed(self.tasks.link_task(self._required_task(), UUID(self._get("task.note-id"))))

    def _task_unlink(self):
        self._task_changed(self.tasks.unlink_task(self._required_task()))

    def _linked_tasks(self):
        self._task_rows(self.tasks.tasks_for_note(self._required_note()))
        self.tabs.select(self.task_page)

    def _task_source(self):
        task = self.tasks.get_task(self._required_task())
        if task.note_id is None:
            raise ValidationError("This task has no source note.")
        self._show_note(self.notes.get_note(task.note_id))
        self.tabs.select(self.note_page)

    def _task_delete(self):
        identifier = self._required_task()
        if self.confirm("Delete task?", "Permanently delete this task?"):
            self.tasks.delete_task(identifier)
            self._task_new()
            self._task_list()


def main(argv=None):
    """Launch a local GUI with an explicit store and task calendar timezone."""
    import argparse
    import sys
    from .notes import NotesService
    from .tasks import TasksService

    parser = argparse.ArgumentParser(description="Local NotesAndTasks GUI; requires Tk and a display.")
    parser.add_argument("--db", required=True, help="Path to the local SQLite database.")
    parser.add_argument("--timezone", required=True, help="Task calendar timezone, e.g. Europe/Kyiv.")
    arguments = parser.parse_args(argv)
    root = notes = tasks = None
    try:
        root = tk.Tk()
        tasks = TasksService(arguments.db, calendar_timezone=arguments.timezone)
        notes = NotesService(arguments.db)
        App(root, notes, tasks)
        root.mainloop()
        return 0
    except tk.TclError:
        print("GUI startup failed: Tk could not open the display.", file=sys.stderr)
        return 1
    except ValidationError as error:
        print(f"Invalid configuration: {error}", file=sys.stderr)
        return 2
    except (DatabaseError, OSError, AuditError):
        print("GUI startup failed: local storage or audit is unavailable.", file=sys.stderr)
        return 1
    finally:
        for service in (notes, tasks):
            if service is not None:
                service.close()
        if root is not None:
            try:
                root.destroy()
            except tk.TclError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
