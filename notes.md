# Development notes

## Missing-ID convention

Decision recorded on 2026-12-03 following the owner's request to resolve the
proposed convention in `docs/TEST_SPEC.md`, section 10.

An operation addressing a note or task by an unknown UUID must return an explicit
not-found outcome. It must not silently succeed or represent a missing entity as
an empty result. Rejected operations leave domain data unchanged; permitted audit
or failure-event records may still be written.

For example, requesting tasks associated with an existing note that has no tasks
returns an empty collection. Requesting tasks for an unknown note returns
not-found. Linking to an unknown note or task is rejected, preserving existing
relationships.

This decision concerns an unknown addressed UUID. It does not prescribe the
response schema, error code, CLI exit status, or handling of an omitted or
malformed identifier; those contracts remain to be defined before implementation.

Traceability: SRS NFR-03 and the addressed note/task operations; TEST_SPEC
TC-N11, TC-T14, TC-R02 and TC-R03. This is a decision record, not evidence that
these tests or behaviors have been implemented. The existing specifications
remain unchanged.
