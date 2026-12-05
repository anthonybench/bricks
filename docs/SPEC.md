# Specification

`sleepybricks` is a Typer CLI for running databricks operations across multiple
workspaces from a single command. It wraps the official `databricks-sdk` and
authenticates by reading profiles from `~/.databrickscfg`.

## Authentication

- Profiles are read from `~/.databrickscfg` (overridable via the standard
  `DATABRICKS_CONFIG_FILE` env var, which the SDK also honors).
- Most commands take a `profile_list`: a comma-separated list of profile names
  such as `dev,stg,us`. The exception is `groups-audit`, which is account-scoped
  and uses an account profile — auto-detected by content (an accounts host +
  `account_id`), or set with `--profile`.
- If the config file is missing, or any requested profile is absent, the CLI
  exits with a clear, actionable message (it never silently fails to auth).

## Commands

| Command                    | Form                                                                                  | Notes                                                                              |
| -------------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `dash-links`               | `dash-links <dashboard_name> <profiles>`                                              | Case-sensitive match. First match per workspace; warns on duplicates.              |
| `sql`                      | `sql -f <file.sql> <profiles>` or `sql -s "<sql>" <profiles>` (`--out`, `--sum`, `--as-sp`) | `-f` requires a `.sql` extension. Input may contain several `;`-separated statements (`;` inside quotes/comments is literal); they run in order per workspace, stopping at the first failure (reported as `statement i/n`), and only the last statement's results are shown/summed/written. Each statement runs independently, so the CLI tracks `USE CATALOG`/`USE SCHEMA` itself and passes them on; other session state (`SET`, temp views) does not carry over. Needs a serverless SQL warehouse (see config). `--as-sp <application_id>` runs the query as a service principal (OAuth M2M; secret from `$SLEEPYBRICKS_SP_SECRET`) instead of your profile identity. |
| `grant`                    | `grant <user\|group\|sp> <principal> <read\|write\|all\|manage> <object> <profiles>` (`--dry-run`) | Grants Unity Catalog privileges. `<object>` is `catalog`, `catalog.schema`, or `catalog.schema.table`; its granularity sets the scope (one table, every table in the schema, or every table in every non-`information_schema` schema). `USE_CATALOG`/`USE_SCHEMA` traversal grants are always issued. Access maps to `SELECT` / `SELECT, MODIFY` / `ALL PRIVILEGES` / `MANAGE`. A `user` principal must be an email; an `sp` is its application id. Runs on the same serverless warehouse as `sql`, stopping at the first failing statement per workspace. `--dry-run` prints the statements per workspace without executing them. |
| `write-secret`             | `write-secret <scope> <key> <profiles>` or `write-secret <scope>.<key> <profiles>`    | Value read from `$SLEEPYBRICKS_SECRET_STAGE`. Scope must exist; otherwise the relevant `create-scope` command is suggested. |
| `create-scope`             | `create-scope <scope_name> <profiles>`                                                | Idempotent: existing scopes are skipped and reported.                              |
| `pull-repo`                | `pull-repo <repo_name> <profiles>`                                                    | Substring match on the repo path; if several match, the first is used with a warning. Pulls latest on its branch.              |
| `run-job`                  | `run-job <job_name> <profiles>`                                                       | Case-sensitive exact match. Job names are not unique; if more than one matches, nothing runs and the count is reported. |
| `run-notebook`             | `run-notebook <notebook_path> <profiles>` (`--param k=v`, `--wait`)                    | Submits a one-time run (no job is created) of the workspace notebook on the cluster named `bricks_personal_cluster_name`, which is started if stopped. Refuses non-notebook paths; a missing cluster suggests `update-clusters`. Returns after submitting, with each run's link; `--wait` blocks (up to 24h per run) and reports the result state. `--param` sets notebook widget values (repeatable). |
| `update-clusters`          | `update-clusters <profiles>`                                                          | Ensures a pinned, single-user, latest-LTS cluster (name/policy from config) exists; creates, rebuilds on old runtime, or (re)pins as needed. |
| `put-file`                 | `put-file <local_path> <databricks_path> <profiles>`                                  | Uploads a local file/notebook; DBFS/filestore vs workspace is inferred from the destination prefix. Notebook source files (`.py`/`.sql`/`.scala`/`.r`/`.ipynb`) sent to a workspace path are imported as notebooks; other files are stored as-is. Overwrites. |
| `propagate-file`           | `propagate-file <source_profile> <databricks_path> <profiles>`                        | Reads the object from `source_profile` and writes it to each target at the same path, overwriting; reports created vs overwritten per target, with a link to each written object (workspace objects → `#workspace<path>`; `/FileStore` files → `/files/…`; other DBFS paths → `-`). DBFS vs workspace inferred from the path, and a notebook source is re-imported as a notebook (type/language detected from the source object). |
| `create-workspace-folder`  | `create-workspace-folder <folder_name> <profiles>`                                    | Path is `/`-prefixed if omitted. Existing folders are skipped and reported.        |
| `snippets`                 | `snippets <name>`                                                                     | Prints a cheat sheet. `paths`: static path reference (no network). `workspaces`: your configured workspaces (display name, profile, URL, cloud from `~/.databrickscfg` + config; region resolved best-effort via a light per-workspace `list-zones` call, `-` when unavailable). Errors with the available topics on an unknown name. |
| `groups-audit`             | `groups-audit [--inactive] [--users <emails>] [--profile <p>]`                        | Account-scoped (no profile list): lists each account group with its member users (email, display name, active) via the account SCIM API. The built-in `account users` all-users group is always excluded (it contains everyone, so it carries no audit signal). `--inactive` keeps only inactive users; `--users` (comma-separated emails, case-insensitive) keeps only those users. Either filter also hides groups left with no matching users. The account profile is auto-detected from `~/.databrickscfg` by content (a section with an accounts host + `account_id`, regardless of name); `--profile` overrides, and zero/multiple candidates prompt for `--profile`. |
| `about`                    | `about`                                                                               | Prints the installed version and the public PyPI + GitHub links. No workspace calls; no `--json`. |

## Global flags

- `-v` / `--version` prints the installed version and best-effort checks PyPI
  for a newer release (2s timeout; silent when offline). It is detected before
  argument parsing, so it works anywhere on the command line — including inside
  another command's arguments — and the rest of the command is ignored.

## Output

All results are rendered with [tabulate](https://pypi.org/project/tabulate/),
using the `bricks_table_style` from the shared sleepy config. Per-workspace rows
are decorated with the configured emoji and display name for each profile.

Most commands also accept `--json`, which emits structured output instead of a
table for pipeline use — a JSON array of per-workspace objects (keyed by the raw
profile name) for the workspace commands, and a group-keyed array for
`groups-audit`. (`snippets` and `about` print prose, so they have no `--json`.)

The `sql` command has two extra output modes: `--out <path>` writes all
workspaces' rows to a single CSV with a leading `profile` column (the `.csv`
extension is enforced), and `--sum <column>` prints each workspace's numeric sum
of a column plus a grand total instead of the rows. The two are mutually
exclusive.

## Configuration

Settings live in the shared sleepy-utils config at `~/sleepyconfig/params.yml`.
Each sleepy util owns only its own `<tool>_<name>` keys and never references
another tool's keys. When the file is absent, sleepybricks writes only its own
section. When a required value is missing, it prints its config snippet and
asks the user to verify their sleepyconfig. The sleepybricks keys are:

- `bricks_table_style` — tabulate table style for all output.
- `bricks_serverless_warehouse_name` — serverless SQL warehouse name; the
  `<env>` token is substituted with the active profile name at lookup time.
- `bricks_env_emojis` — per-profile emoji for output labels.
- `bricks_display_names` — per-profile friendly names for output labels.
- `bricks_personal_cluster_name` — cluster name ensured by `update-clusters` and used by `run-notebook`.
- `bricks_personal_cluster_policy` — cluster policy name applied by `update-clusters`.

The cluster keys are required only by `update-clusters` (and the name by
`run-notebook`); other commands do not force them to be present.

## Error handling

- Credential/profile problems abort the whole command with a single message.
- Per-workspace failures (auth, missing warehouse, API errors) are captured into
  the output table/section for that workspace so one bad workspace does not abort
  the others.
