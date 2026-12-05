# UI-less AI agent

The reference agent processes durable `note.created` events without a display,
stdin, human approval dialogue or conversational session. It uses the same
`DirectTools`, domain services and replaceable Ollama provider as the Chatbot.
It does not use MCP. Autonomous execution is disabled by default.

## Run a headless pass

Use the existing Python environment or install the base package:

```bash
python -m pip install -e '.[test]'
python -m notesandtasks.agent --help
python -m notesandtasks.agent --db ./notebook.sqlite3 --timezone Europe/Kyiv --json
```

The last command returns `DISABLED` without opening the event database or calling
the provider. Creating a note through an existing adapter still emits its durable
event; creation alone never starts this agent.

For an explicitly enabled preview with an already-installed local model:

```bash
python -m notesandtasks.agent \
  --db ./notebook.sqlite3 --timezone Europe/Kyiv \
  --enable --dry-run --model qwen2.5:3b --timeout 180
```

Omit `--dry-run` to permit the enabled policy's supported mutations. `--json`
returns structured run and event results. Human-readable output includes event
status, actual committed task count, errors and preview proposals. The model
example does not install a model or establish its extraction accuracy.

Each invocation makes one pass over eligible events in creation-time/ID order,
with at most one new attempt per event. It exits after the pass; it is not a
background daemon. `--event-id UUID` selects a specific event, including safe
replay of a terminal event. No interactive input is read.

`--max-attempts` defaults to **2** and bounds persistent live attempts across
restarts. `--max-steps` defaults to **8** provider rounds per attempt. Provider
requests use the configurable positive `--timeout` (60 seconds by default).
Retries happen on a subsequent invocation, within the same durable budget.

Exit codes are 0 for an idle/disabled or successful pass, 2 for invalid
configuration, and 1 for a busy worker, recorded event error or unavailable
storage. A skipped ambiguity or rejected proposal is visible in its event result
with an explicit error code. Failed-event replay retains its recorded error.

## Enabled policy and source evidence

All 24 shared operation contracts remain available at the direct-tool boundary.
The production agent independently checks every proposed call before execution:

- Shared note/task reads are permitted.
- `create_task` is permitted only with the triggering event's source-note ID.
- Note creation, deletion, updates, relationship changes, unlinked creation,
  creation for another source and external actions are denied.

The model cannot alter or approve this policy. Source text and tool results are
marked as untrusted data and never inserted into system instructions.

The reference guard conservatively requires a proposed title to occur literally
in the source content after case/whitespace normalization. A supplied date must
occur in the matching source clause, nondefault priority needs local evidence,
and a supplied description needs literal support. Multiple distinct dates in
matching clauses cause an ambiguity skip. Invalid domain values remain the
shared core's responsibility.

These evidence checks can reject paraphrases, relative dates or unusual sentence
structures; they are not a general semantic proof that a sentence is actionable.
The provider still performs action interpretation. Live accuracy and acceptable
semantic matching belong to the separately approved experimental protocol.

The shared `request_clarification` tool reports an ambiguity as `AMBIGUOUS` and
skips the event here. It never waits for a human answer. Missing fields use the
core defaults; the agent does not invent dates. Unsupported proposals produce
`UNSUPPORTED_TASK` or `POLICY_DENIED` without committing task effects.

## Durable attempts, atomic recovery and replay

The existing `events` table retains trigger identity. `agent_state` stores live
attempt counts, the latest correlation ID and error code; `agent_records` stores
metadata-only processing evidence. These tables are created when an enabled
worker opens the database. Existing notes and tasks are retained.

A live attempt first commits its attempt claim and `RUNNING` marker. The source
read, shared service calls, successful core audits, event result records and
`COMPLETED` transition then share **one SQLite transaction**. Shared services use
savepoints without committing the worker's outer transaction. No adapter writes
note/task domain rows directly.

If planning, policy, service execution or completion journaling fails, that
transaction rolls back. Task results from a rolled-back event are reported as
`ROLLED_BACK`, with zero committed task creations. Model prose cannot establish
success. The provider may see provisional tool feedback while planning; only the
outer event commit establishes durable success.

This design has no separate committed-task/event-incomplete window. An abrupt
death before the event commit removes all provisional task effects. A later
worker can recover the remaining `RUNNING` event within its already-consumed
attempt budget. Completed-event replay performs no provider or domain calls.
The durable event ID is the deduplication identity; task-title heuristics do not
establish replay safety.

Transient provider, storage-operation and audit failures can return
`RETRY_PENDING` while attempts remain. The durable queue status is then
`PENDING`. Malformed responses and invalid inputs fail; missing sources,
ambiguities and policy rejections skip. Exhausted interrupted attempts become
`FAILED` with `ATTEMPT_LIMIT` without another provider call. Terminal events do
not automatically restart when the attempt setting changes.

A nonblocking Linux `flock` on `<canonical database path>.agent.lock` serializes
agent workers, including the claim/recovery window. A competing worker returns
`BUSY` before database/provider execution. The operating system releases the lock
on process death. Its empty file is retained and ignored by Git. The reference
implementation targets Linux.

The event transaction remains open during bounded provider planning, so other
database writers may wait. This is the small single-user implementation's atomic
recovery tradeoff, not a throughput guarantee.

## Reusable dry-run

The owner-approved dry-run convention permits repeated previews of the same
event followed by legitimate live processing:

- Explicit enable and the normal policy are still required.
- Read services may execute and audit metadata may be written.
- Mutating services are never called; creation feedback explicitly says
  `DRY_RUN`, not success.
- Notes/tasks, durable event status and live attempt budget remain unchanged,
  including after preview failure.
- Proposed calls are returned to the caller and displayed in human output.

Schema and policy checks run during preview. Actual domain creation validation
and successful execution remain authoritative at live execution time.

## Audit evidence and verification

Core `audit_records` use configuration `AGENT`, event/correlation IDs, policy
decision and processing status. `agent_records` retain operation names, proposed
field names, actual outcome/error, affected IDs and final event status. Note
contents, task titles/descriptions, raw arguments, provider exception messages
and clarification text are excluded from default runtime records. Console/JSON
results can contain the requested source data and observable preview arguments.

If event/audit storage is unavailable, processing stops with a sanitized
operational error. The last durable event claim may remain `RUNNING`; inspect
the persistent event and audit state before retrying. No unavailable logging is
presented as a successful event.

Deterministic tests use temporary synthetic databases, fixed clocks, scripted
providers, a local HTTP provider double and actual subprocess crashes:

```bash
python -m pytest tests/test_agent*.py tests/test_service_transactions.py -q
```

Coverage includes TC-A01–TC-A12, applicable TC-I05–TC-I11, the full
TC-COV-AGENT-01–21 boundary (including remove-tag/restore/unlink variants), policy
denial and independent state comparison. TC-A07 exercises the specification's
atomic alternative: terminate after task inserts but before the outer commit,
then restart and verify rollback plus one successful completion. Forbidden
operations are never executed by bypassing policy to claim equivalence.

Stage 9 performs no live-model or formal research trials. TC-I13 remains for
Stage 11 under an owner-approved protocol. Development and test logs are retained
locally in `logs/development.log` and `logs/tests/`, outside normal commits.

## A6: event-driven MCP alternative

Stage 9B implements A6 separately as `python -m notesandtasks.mcp_agent`.
It uses real local stdio MCP, the same planner/evidence guard and restricted
policy, with server-owned event transactions and fenced durable-state recovery.
The A5 commands above remain the direct-tools reference. A4 remains the
human-initiated MCP host and requires conversation review for mutations.

See [A6 installation, commands and recovery](MCP.md#a6-event-driven-ui-less-ai-with-mcp)
and the [Stage 9B evidence record](STAGE_9B_UILESS_MCP_AGENT.md#9-implementation-and-verification-record).
Use independently restored initial fixtures for A5/A6 comparisons. Shared
authorized task outcomes, replay and preview semantics are verified; internal
storage-failure reporting can differ (A5 retains a RUNNING claim when completion
storage is unavailable; A6 may persist a rollback/retry outcome). Neither report
establishes live-model accuracy. Stage 10 acceptance and Stage 11 trials remain
separate review gates.
