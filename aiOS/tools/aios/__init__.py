"""aios — the aiOS Python tooling as one importable package.

Each subpackage is one domain: `core` (config and git), `vault` (the vault and the
compiled wiki) and `inspector` (the inspector's grader and pull-request client). Every
subpackage may import `core` and nothing beside it; `aios/tests/test_structure.py`
enforces that.

The scripts people and schedules run stay where they always were — `vault/`, `wiki/`,
`inspector/` — as thin entry scripts over this package, because skills, runbooks,
schedules and installed hooks cite those paths.
"""
