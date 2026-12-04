"""Conservative literal source evidence for autonomous task proposals."""

import re


def _normalized(value):
    return " ".join(value.split()).casefold()


def evidence_error(arguments, content, default_priority):
    """Reject unsupported fields; semantic paraphrases require a later trial protocol."""
    title = _normalized(arguments["title"])
    if not title:
        return None  # The shared core, not this policy, rejects blank titles.
    clauses = [_normalized(part) for part in re.split(r"[.!?;\n]+",content)]
    matches = [clause for clause in clauses if title in clause]
    if not matches:
        return "UNSUPPORTED_TASK"
    evidence = " ".join(matches)
    dates = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b",evidence))
    if len(dates)>1:
        return "AMBIGUOUS"
    if arguments.get("due_date") is not None and arguments["due_date"] not in dates:
        return "UNSUPPORTED_TASK"
    priority = arguments.get("priority",default_priority)
    if priority != default_priority and not re.search(r"\b"+re.escape(priority.casefold())+r"\b",evidence):
        return "UNSUPPORTED_TASK"
    description = _normalized(arguments.get("description",""))
    if description and description not in evidence:
        return "UNSUPPORTED_TASK"
    return None
