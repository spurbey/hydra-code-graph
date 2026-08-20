# Agent notes

## Read first

- `docs/07_BACKLOG_AND_KNOWN_ISSUES.md` — living backlog of deferred work, resolved findings,
  verified HydraDB constraints, and the forward build roadmap. **Update it whenever a finding
  is resolved, reframed, or deferred.**
- `docs/02_HYDRADB_SCHEMA.md`, `docs/06_CODE_ARCHITECTURE.md` — schema and architecture contracts.
  Keep code and docs in sync; do not commit `docs/`.

## Conventions

- Lean for the hackathon (deadline: Aug 20 2026 23:59 PT): no dead code, no gold-plating.
  Writers/edges ship with their producers.
- Tests: `python -m pytest -q` must stay green. Run serially — integration tests share node ids,
  concurrent pytest processes corrupt each other. Node ids are `{repo}:func:{qname}`-hashed;
  string selection (e.g. MSpaths `sourceValues`) uses the `entity_key` property.
- HydraDB constraints are verified — cite `docs/07` instead of re-deriving.