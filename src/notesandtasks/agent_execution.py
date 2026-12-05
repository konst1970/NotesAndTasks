"""Shared autonomous policy, evidence and operation records; owners control commit."""

from copy import deepcopy
from uuid import UUID

from .audit import OperationContext
from .agent_planner import PlanningStopped as _Stop
from .agent_policy import evidence_error
from .direct_tools import ToolInputError
from .events import EventState
from .tool_backend import ToolBackend


class AgentExecution:
    """Authorize direct service execution identically for A5 and the A6 server.

    Success can be provisional. The event owner supplies the shared transaction
    and is solely responsible for reporting its committed outcome.
    """

    def __init__(self, tools: ToolBackend, state: EventState, *, dry_run=False, configuration="AGENT"):
        self.tools, self.state = tools, state
        self.dry_run, self.configuration = dry_run, configuration
        self.results, self.records, self.proposals = [], [], []
        self.source_content = None
        schemas = tools.schemas()
        self.fields = {item["function"]["name"]: set(item["function"]["parameters"]["properties"])
                       for item in schemas}
        self.fields["request_clarification"] = {"question"}
        self.default_priority = next(item["function"]["parameters"]["properties"]["priority"]["default"]
            for item in schemas if item["function"]["name"] == "create_task")

    def execute(self, name, arguments):
        call = {"name": name, "arguments": arguments}
        state, results, records = self.state, self.results, self.records
        entry = dict(operation=name if name in self.fields else "<unknown>",policy_decision="DENY",outcome="REJECTED",
                     proposed_fields=sorted(set(arguments)&self.fields.get(name,set())),entity_ids=[],error_code="POLICY_DENIED")
        records.append(entry)
        if name == "request_clarification":
            if set(arguments)!={"question"} or not isinstance(arguments["question"],str) or not arguments["question"].strip():
                entry.update(outcome="FAILURE",error_code="MODEL_ERROR")
                raise _Stop("MODEL_ERROR")
            entry.update(policy_decision="REPORT",outcome="AMBIGUOUS",error_code="AMBIGUOUS")
            raise _Stop("AMBIGUOUS",status="SKIPPED")
        try:
            mutating = self.tools.is_mutating(name)
        except ToolInputError:
            raise _Stop("POLICY_DENIED",status="SKIPPED") from None
        if mutating and (name != "create_task" or arguments.get("note_id") != state.note_id):
            raise _Stop("POLICY_DENIED",status="SKIPPED")
        if name == "create_task":
            try:
                self.tools.prepare(name,arguments)
            except ToolInputError:
                pass  # Preserve the shared boundary's structured input error.
            else:
                if self.source_content is None:
                    self.execute("get_note", {"note_id": state.note_id})
                code = evidence_error(arguments,self.source_content,self.default_priority)
                if code:
                    entry["error_code"]=code
                    raise _Stop(code,status="SKIPPED")
        context = OperationContext(configuration=self.configuration,correlation_id=UUID(state.correlation_id),
            event_id=UUID(state.id),policy_decision="ALLOW",processing_status="DRY_RUN" if self.dry_run else "RUNNING")
        entry["policy_decision"]="ALLOW"
        if self.dry_run and mutating:
            try:
                self.tools.prepare(name,arguments)
            except ToolInputError:
                entry.update(outcome="FAILURE",error_code="INVALID_ARGUMENT")
                raise _Stop("INVALID_ARGUMENT") from None
            self.proposals.append(deepcopy(call))
            outcome={"ok":False,"error":{"code":"DRY_RUN","message":"Proposal only; operation was not executed."}}
            entry.update(outcome="DRY_RUN",error_code=None)
            results.append({"tool":name,"outcome":outcome})
            return outcome
        outcome = self.tools.execute(name,arguments,context=context)
        results.append({"tool":name,"outcome":outcome})
        entry.update(outcome="SUCCESS" if outcome["ok"] else "FAILURE",
                     error_code=None if outcome["ok"] else outcome["error"]["code"])
        if outcome["ok"]:
            values=outcome["result"] if isinstance(outcome["result"],list) else [outcome["result"]]
            entry["entity_ids"]=[value["id"] for value in values if isinstance(value,dict) and "id" in value]
        if not outcome["ok"]:
            raise _Stop(outcome["error"]["code"])
        if name == "get_note" and arguments.get("note_id") == state.note_id:
            self.source_content = outcome["result"]["content"]
        return outcome

    def journal(self, store, status, error_code=None):
        state, records = self.state, self.records
        for record in records:
            values=deepcopy(record)
            if status != "COMPLETED" and values["operation"]=="create_task" and values["outcome"]=="SUCCESS":
                values.update(outcome="ROLLED_BACK",entity_ids=[],error_code="ROLLED_BACK")
            store.record(state,**values)
        store.record(state,"event","DENY" if error_code=="POLICY_DENIED" else "N/A",
                          "FAILURE" if error_code else "DRY_RUN" if status=="DRY_RUN" else "SUCCESS",
                          error_code=error_code,status=status)
