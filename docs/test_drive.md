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

Workspace commands take a comma-separated `profile_list` naming the profiles to act on, e.g. `dev,stg,us` (`groups-audit` is account-scoped and takes none; `snippets` and `about` need none). If the config file or a requested profile is missing, the command exits with an actionable message and does nothing.

## Using the CLI

After setup, the `sleepybricks` command is available in your shell (or run it with `uv run sleepybricks ...`). Every command except `snippets` and `about` accepts `--json` to emit structured output instead of a table.

### `dash-links` — find dashboard links across workspaces

```bash
sleepybricks dash-links "Scheduled Triage Device Metrics" "dev,us"
```

Dashboard names are matched case-sensitively. Names are not unique in databricks; the first match per workspace is used and a warning is shown when duplicates exist.

### `sql` — run a query across workspaces

```bash
sleepybricks sql -s "select * from my_tbl" "dev,stg,us"
sleepybricks sql -f ./queries/audit.sql "dev,stg"
sleepybricks sql -s "use catalog main; select * from sales.orders" "dev"    # multiple statements
sleepybricks sql -s "select revenue from sales" "dev,stg" --sum revenue   # per-workspace + grand total
sleepybricks sql -f ./queries/audit.sql "dev,stg" --out ./audit           # writes ./audit.csv
export SLEEPYBRICKS_SP_SECRET='<client-secret>'
sleepybricks sql -s "select 1" "dev,stg" --as-sp 390ecd65-...             # run as a service principal
```

Exactly one of `-s/--string` or `-f/--file` is required; `-f` requires a `.sql` extension. SQL needs a serverless SQL warehouse in each workspace, resolved from the configured `bricks_serverless_warehouse_name` (see Configuration).

- Multiple `;`-separated statements run in order per workspace, stopping at the first failure; only the **last** statement's results are shown (and used by `--out`/`--sum`), like the SQL editor. `;` inside quotes or comments is not a separator. `USE CATALOG`/`USE SCHEMA` carry over to later statements, but other session state (`SET`, temp views) does not, because each statement executes independently.
- `--out <path>` writes all workspaces' rows to one CSV with a leading `profile` column. The `.csv` extension is enforced (`audit` → `audit.csv`, `audit.txt` → `audit.txt.csv`).
- `--sum <column>` prints each workspace's numeric sum of the column plus a grand total, instead of the rows.
- `--out` and `--sum` are mutually exclusive.
- `--as-sp <application_id>` runs the query as that service principal (OAuth M2M) rather than your profile identity — useful when the SP owns the objects. The OAuth client secret is read from `$SLEEPYBRICKS_SP_SECRET` (not the command line); it authenticates against each profile's host.

### `grant` — grant Unity Catalog privileges

```bash
sleepybricks grant group data_science read my_catalog.sales.orders "dev,stg"   # one table
sleepybricks grant user ada@x.com write my_catalog.sales "dev,stg"            # every table in the schema
sleepybricks grant sp 390ecd65-... manage my_catalog "dev" --dry-run            # preview a catalog-wide grant
```

Arguments are `<user|group|sp> <principal> <read|write|all|manage> <object> <profiles>`. A `user` principal must be an email; an `sp` is the service principal's application id. The object's granularity sets the scope: a table grants on that table, a schema on every table in it, and a catalog on every table in every schema (skipping `information_schema`). `USE_CATALOG` and `USE_SCHEMA` traversal grants are always issued first. Access maps to `read` → `SELECT`, `write` → `SELECT, MODIFY`, `all` → `ALL PRIVILEGES`, `manage` → `MANAGE`.

Statements run on the same serverless warehouse as `sql`; in each workspace execution stops at the first failing statement and reports it. `--dry-run` resolves the tables and prints the exact statements per workspace without executing anything.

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

Matches the repo by name within its workspace path (substring match; if several match, the first is used with a warning) and pulls the latest commit on its current branch.

### `run-job` — trigger a job by name

```bash
sleepybricks run-job "Nightly ETL" "dev,stg"
```

Matches the job name case-sensitively. Job names are not unique in databricks; if more than one job shares the exact name in a workspace, nothing is run there and the matching count is reported instead.

### `run-notebook` — run a notebook on your personal cluster

```bash
sleepybricks run-notebook /Users/me@co.com/my_notebook "dev,stg"
sleepybricks run-notebook /Users/me@co.com/my_notebook "dev" --param day=2026-12-04 --wait
```

Runs the notebook ad hoc on the cluster named `bricks_personal_cluster_name` (see `update-clusters`), as if you'd attached it in the UI and clicked Run all. It submits a **one-time run**: no job is created, though the run is listed under Job Runs with its own output page. A stopped cluster is started automatically. By default the command returns after submitting and prints each run's link; `--wait` blocks until every run finishes (up to 24h each) and reports success or the failure state. `--param key=value` (repeatable) sets notebook widget values. A path that isn't a notebook is refused, and a missing cluster suggests running `update-clusters`.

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
sleepybricks propagate-file dev /Users/me@co.com/my_notebook "stg,us"
```

Reads the object at the given path from the **source** workspace (`dev` here) and writes it to each target (`stg`, `us`) at the same path, overwriting when it already exists. Each target reports whether it was **created** or **overwritten**, with a link to the written copy (`/FileStore` files link to their `/files/` URL; other DBFS paths show `-`). DBFS vs workspace is inferred from the path, and a notebook source is re-imported as a **notebook** (its type/language is read from the source object, so it doesn't land as a plain file). If the source can't be read, nothing is written and the command exits non-zero.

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

### `about` — print project links

```bash
sleepybricks about
```

Prints the installed version and the public PyPI and GitHub links. No workspace calls.

### Version

```bash
sleepybricks --version          # or -v
```

Prints the installed version and best-effort checks PyPI for a newer release (silent when offline). It is detected anywhere on the command line, so `sleepybricks sql … --version` prints the version and runs nothing else.

### Help

```bash
sleepybricks --help
sleepybricks sql --help
```

## Configuration

`sleepybricks` reads its settings from the shared `~/sleepyconfig/params.yml`, writing only its own `bricks_*` section if the file is absent. See the [README](../README.md#configure) for the full list of keys (`bricks_table_style`, `bricks_serverless_warehouse_name`, `bricks_env_emojis`, `bricks_display_names`, `bricks_personal_cluster_name`, `bricks_personal_cluster_policy`).

## Teardown

```bash
rm -rf .venv
```
