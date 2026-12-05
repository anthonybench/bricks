# Project Outline

How the repository is laid out and what each area is responsible for.

```txt
bricks/                              # repository root (PyPI package: sleepybricks)
├── .github/workflows/publish.yml    # CI: test, build, and publish to PyPI on push to main
├── sleepybricks/                    # Application package
│   ├── __init__.py
│   ├── main.py                      # Entrypoint: assembles the root Typer app, pre-scans -v/--version
│   ├── cli/
│   │   ├── __init__.py
│   │   ├── runtime.py               # Shared command bootstrap (config + profile resolution)
│   │   └── commands/
│   │       ├── __init__.py          # Auto-registers all command modules
│   │       ├── about.py             # `about` (version + PyPI/GitHub links)
│   │       ├── dash_links.py        # `dash-links <name> <profiles>`
│   │       ├── grant.py             # `grant <type> <principal> <access> <object> <profiles>`
│   │       ├── groups_audit.py      # `groups-audit` (account-level, no profiles)
│   │       ├── propagate_file.py    # `propagate-file <src> <remote> <profiles>`
│   │       ├── pull.py              # `pull-repo <name> <profiles>`
│   │       ├── put_file.py          # `put-file <local> <remote> <profiles>`
│   │       ├── run_job.py           # `run-job <name> <profiles>`
│   │       ├── run_notebook.py      # `run-notebook <path> <profiles>` (one-time run on personal cluster)
│   │       ├── secrets.py           # `write-secret ...` and `create-scope ...`
│   │       ├── snippets.py          # `snippets <name>` (cheat sheets + workspace list)
│   │       ├── sql.py               # `sql -f|-s ... <profiles>`
│   │       ├── update_clusters.py   # `update-clusters <profiles>`
│   │       └── workspace_folder.py  # `create-workspace-folder <name> <profiles>`
│   ├── core/
│   │   ├── __init__.py
│   │   ├── about.py                 # Public PyPI/GitHub links (GitHub URL from package metadata)
│   │   ├── config.py                # App config (table style, warehouse, labels, cluster settings)
│   │   ├── credentials.py           # ~/.databrickscfg discovery and profile validation
│   │   ├── grants.py                # Pure Unity Catalog GRANT statement builders
│   │   ├── logging.py               # Shared logging setup
│   │   ├── sleepy_params.py         # Shared sleepy-utils config (~/sleepyconfig/params.yml)
│   │   ├── statements.py            # Pure multi-statement SQL splitting + USE tracking
│   │   ├── version.py               # Installed version + best-effort PyPI update check
│   │   └── workspace.py             # Workspace/Account client factories, warehouse lookup, SQL runner, file up/download
│   └── utils/
│       ├── __init__.py
│       ├── exporting.py             # CSV export helpers (stdlib csv)
│       └── formatting.py            # Table + JSON output helpers (renderTable, emitRows)
├── tests/
│   ├── conftest.py                  # Isolates sleepy + databricks config from the real home
│   ├── fakes.py                     # Configurable WorkspaceClient stand-in
│   ├── cli/                         # One test module per command (test_<command>.py)
│   └── core/                        # Pure-helper tests (config, credentials, statements, links, …)
├── tools/                           # Scripts for humans to run
│   ├── format.sh                    # Format shell, Python, and Markdown
│   └── test.sh                      # Run the test suite
├── docs/                            # Single-purpose documentation files
│   ├── SPEC.md                      # Application specification
│   ├── OUTLINE.md                   # This file
│   ├── test_drive.md                # Setup, testing, and CLI usage guide
│   ├── new_command.md               # How to add a new command
│   └── publish.md                   # Release to PyPI
├── LICENSE
├── README.md                        # Project overview, commands, configuration
├── TODO.md                          # Planned work
├── pyproject.toml                   # Package metadata and dependencies
└── uv.lock                          # Locked dependency versions
```

## Responsibilities

- **`cli/commands/`** — one module per command (or closely related pair). Each exposes a `register(app)` function; `commands/__init__.py` discovers and registers them so new commands can be dropped in freely.
- **`cli/runtime.py`** — `bootstrap()` loads the shared config and resolves the requested profiles, converting credential problems into a clean non-zero exit. Lives outside `commands/` so it is not picked up by command auto-discovery.
- **`core/credentials.py`** — locates `~/.databrickscfg` (honoring `DATABRICKS_CONFIG_FILE`), lists available profiles, and validates the requested ones, raising `CredentialError` with actionable messages.
- **`core/workspace.py`** — builds a `WorkspaceClient` per profile (or as a service principal, or an `AccountClient`), resolves the serverless warehouse id by name, runs SQL statements to completion, and uploads/downloads files and notebooks (DBFS vs workspace inferred from the path).
- **`core/config.py`** — the single place that maps the shared sleepy params onto a typed `AppConfig` (table style, warehouse name template, per-profile emoji/display labels), plus the lazily-required personal-cluster settings.
- **`core/sleepy_params.py`** — the shared "sleepy utils" config contract; an identical copy lives in each sleepy tool.
- **`core/statements.py`** — splits `sql` input on top-level `;` and recognizes `USE` statements, with no SDK calls.
- **`core/grants.py`** — parses Unity Catalog names and builds `GRANT` statements with no SDK calls, so it is unit-testable in isolation.
- **`core/version.py`** / **`core/about.py`** — version reporting (the `-v`/`--version` pre-scan and PyPI update check) and the public project links.
- **`utils/`** — cross-cutting helpers with no command-specific logic (table/JSON output, CSV export).

## Adding a command

1. Create `sleepybricks/cli/commands/<name>.py` exposing `register(app)`.
2. Inside, define the Typer command and call `bootstrap(profile_list)` to get the config and validated profiles.
3. Iterate profiles, build a client with `getClient(profile)`, capture per-profile failures into the result, and render with `emitRows(...)` (table or `--json`).
4. Add a test under `tests/cli/` using the `FakeClient` from `tests/fakes.py`.
