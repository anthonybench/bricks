# Test Drive Guide

## Setup

Create a virtual environment and install the package with dev dependencies using [uv](https://docs.astral.sh/uv/):

```bash
uv venv
uv pip install -e ".[dev]"
```

The `-e` flag installs in editable mode — changes to source files take effect immediately without reinstalling.

## Running Tests

```bash
uv run pytest tests/
```

To see verbose output:

```bash
uv run pytest tests/ -v
```

The suite uses a configurable fake databricks client (`tests/fakes.py`) and isolates both the shared sleepy config and `~/.databrickscfg` to temp paths (`tests/conftest.py`), so tests never touch your real config or a live workspace.

## Authentication

`sleepybricks` reads workspace credentials from `~/.databrickscfg` — the same file the databricks CLI uses. Create it (once per workspace) before running real commands:

```bash
databricks configure --token
```

Every command takes a comma-separated `profile_list` naming the profiles to act on, e.g. `dev,stg,us`. If the config file or a requested profile is missing, the command exits with an actionable message and does nothing.

## Using the CLI

After setup, the `sleepybricks` command is available in your shell (or run it with `uv run sleepybricks ...`). Every command accepts `--json` to emit structured rows instead of a table.

### `dash-links` — find dashboard links across workspaces

```bash
sleepybricks dash-links "Scheduled Triage Device Metrics" "dev,eu"
```

Dashboard names are matched case-sensitively. Names are not unique in databricks; the first match per workspace is used and a warning is shown when duplicates exist.

### `sql` — run a query across workspaces

```bash
sleepybricks sql -s "select * from my_tbl" "dev,stg,us"
sleepybricks sql -f ./queries/audit.sql "dev,stg"
sleepybricks sql -s "select revenue from sales" "dev,stg" --sum revenue   # per-workspace + grand total
sleepybricks sql -f ./queries/audit.sql "dev,stg" --out ./audit           # writes ./audit.csv
export SLEEPYBRICKS_SP_SECRET='<client-secret>'
sleepybricks sql -s "select 1" "dev,stg" --as-sp 390ecd65-...             # run as a service principal
```

Exactly one of `-s/--string` or `-f/--file` is required; `-f` requires a `.sql` extension. SQL needs a serverless SQL warehouse in each workspace, resolved from the configured `bricks_serverless_warehouse_name` (see Configuration).

- `--out <path>` writes all workspaces' rows to one CSV with a leading `profile` column. The `.csv` extension is enforced (`audit` → `audit.csv`, `audit.txt` → `audit.txt.csv`).
- `--sum <column>` prints each workspace's numeric sum of the column plus a grand total, instead of the rows.
- `--out` and `--sum` are mutually exclusive.
- `--as-sp <application_id>` runs the query as that service principal (OAuth M2M) rather than your profile identity — useful when the SP owns the objects. The OAuth client secret is read from `$SLEEPYBRICKS_SP_SECRET` (not the command line); it authenticates against each profile's host.

### `write-secret` — write a secret into a scope

The secret value is read from the `SLEEPYBRICKS_SECRET_STAGE` environment variable, never the command line (so it stays out of shell history and `ps`):

```bash
export SLEEPYBRICKS_SECRET_STAGE='s3cret'
sleepybricks write-secret my_scope api_key "dev,stg"
sleepybricks write-secret my_scope.api_key "dev,stg"   # dotted shorthand
```

The scope must already exist; if it does not, the relevant `create-scope` command is suggested.

### `create-scope` — create a secret scope

```bash
sleepybricks create-scope my_scope "dev,stg,us"
```

Idempotent: existing scopes are skipped and reported as already present.

### `pull-repo` — pull the latest commit for a repo

```bash
sleepybricks pull-repo databricks_templates "dev,stg,us"
```

Matches the repo by name within its workspace path and pulls the latest commit on its current branch.

### `run-job` — trigger a job by name

```bash
sleepybricks run-job "Nightly ETL" "dev,stg"
```

Matches the job name case-sensitively. Job names are not unique in databricks; if more than one job shares the exact name in a workspace, nothing is run there and the matching count is reported instead.

### `update-clusters` — ensure a personal cluster in each workspace

```bash
sleepybricks update-clusters "dev,stg,us"
```

Ensures a pinned, single-user cluster named `bricks_personal_cluster_name`, using the `bricks_personal_cluster_policy` policy (both from config), on the latest LTS runtime. It creates and pins the cluster when missing, unpins/tears down/rebuilds it when on an old runtime, or simply (re)pins it when already current. Errors gracefully if the policy is not found.

### `put-file` — upload a local file/notebook

```bash
sleepybricks put-file ./setup.py /Users/me@co.com/setup.py "dev,stg"   # workspace tree
sleepybricks put-file ./data.csv /FileStore/tmp/data.csv "dev,stg"     # DBFS / filestore
```

Uploads a local file to the same destination path in each workspace. The destination API is chosen automatically: paths under `dbfs:/`, `/dbfs/`, or `/FileStore` go to DBFS; everything else goes to the workspace object tree. Notebook source files (`.py`, `.sql`, `.scala`, `.r`, `.ipynb`) sent to a workspace path are imported as **notebooks** (not plain files); anything else is stored as-is. Existing files are overwritten.

### `propagate-file` — copy a file between workspaces

```bash
sleepybricks propagate-file dev /Users/me@co.com/my_notebook "qa,stg"
```

Reads the object at the given path from the **source** workspace (`dev` here) and writes it to each target (`qa`, `stg`) at the same path, overwriting when it already exists. Each target reports whether it was **created** or **overwritten**. DBFS vs workspace is inferred from the path, and a notebook source is re-imported as a **notebook** (its type/language is read from the source object, so it doesn't land as a plain file). If the source can't be read, nothing is written and the command exits non-zero.

### `create-workspace-folder` — make a workspace folder

```bash
sleepybricks create-workspace-folder /Shared/my_folder "dev,stg"
```

The path is `/`-prefixed if omitted. Existing folders are skipped and reported.

### `snippets` — print a local cheat sheet

```bash
sleepybricks snippets paths        # path reference
sleepybricks snippets workspaces   # your configured workspaces at a glance
```

Prints quick reference notes for a topic:

- `paths` — workspace vs DBFS vs filestore paths, and when to use `dbfs:/` vs `/dbfs/` vs `/`. Purely static; no workspace connection or credentials needed.
- `workspaces` — a table of your configured workspaces (display name, profile, URL, cloud, region) sourced from `~/.databrickscfg` and your sleepyconfig display names. Cloud is derived from the host. Region is resolved best-effort via a light per-workspace `list-zones` call (AWS-oriented, since databricks URLs don't encode region); it shows `-` for clouds/profiles where it can't be determined.

An unknown topic exits with the list of available topics.

### `groups-audit` — audit account-level groups and users

```bash
sleepybricks groups-audit                                # every group and its users
sleepybricks groups-audit --inactive                     # only likely-departed users
sleepybricks groups-audit --users "ada@x.com,bob@x.com"  # only these users
sleepybricks groups-audit --profile my_account           # pick an account profile
```

Account-scoped, so it takes **no** profile list. It prints a table per account group (email, display name, active), always excluding the built-in `account users` all-users group. `--inactive` keeps only inactive users — likely former employees who should be removed. `--users` (comma-separated emails, matched case-insensitively) keeps only those users. Either filter also hides any group left with no matching users, and the two compose (e.g. `--users … --inactive` shows only those users who are inactive). The account profile is **auto-detected** from `~/.databrickscfg` by content — any section with an accounts host (`accounts.<cloud>.databricks.com`) and an `account_id`, regardless of its name. If there are zero or several such profiles, it asks you to pick one with `--profile`.

### Help

```bash
sleepybricks --help
sleepybricks sql --help
```

## Configuration

`sleepybricks` reads its settings from the shared `~/sleepyconfig/params.yml`, writing only its own `bricks_*` section if the file is absent. See the [README](../README.md#configuration) for the full list of keys (`bricks_table_style`, `bricks_serverless_warehouse_name`, `bricks_env_emojis`, `bricks_display_names`, `bricks_personal_cluster_name`, `bricks_personal_cluster_policy`).

## Teardown

```bash
rm -rf .venv
```
