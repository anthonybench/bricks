"""``sql`` command: run a SQL statement across workspaces."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import typer
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementResponse, StatementState

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.config import AppConfig
from sleepybricks.core.credentials import loadProfileHosts
from sleepybricks.core.statements import parseUse, splitStatements
from sleepybricks.core.workspace import (
    findWarehouseId,
    getClient,
    getServicePrincipalClient,
    runStatement,
)
from sleepybricks.utils.exporting import resolveCsvPath, writeCsvRows
from sleepybricks.utils.formatting import renderTable

# When running --as-sp, the service principal's OAuth client secret is read from
# here rather than the command line, so it never lands in shell history or `ps`.
SP_SECRET_ENV_VAR = "SLEEPYBRICKS_SP_SECRET"


@dataclass
class _ProfileResult:
    """A single workspace's query outcome."""

    profile: str
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    error: Optional[str] = None


def _resolveStatements(sql_file: Optional[Path], sql_string: Optional[str]) -> list[str]:
    """Resolve the SQL input and split it into individual statements.

    Args:
        sql_file: Path to a ``.sql`` file, when provided.
        sql_string: Literal SQL text, when provided.

    Returns:
        The statements to execute, in order.

    Raises:
        typer.BadParameter: If the input is invalid or contains no statements.
    """

    statements = splitStatements(_resolveStatement(sql_file, sql_string))
    if not statements:
        raise typer.BadParameter("No SQL statements found in the input.")
    return statements


def _resolveStatement(sql_file: Optional[Path], sql_string: Optional[str]) -> str:
    """Resolve the SQL text from the mutually-exclusive ``-f``/``-s`` options.

    Args:
        sql_file: Path to a ``.sql`` file, when provided.
        sql_string: Literal SQL text, when provided.

    Returns:
        The SQL statement to execute.

    Raises:
        typer.BadParameter: If neither or both options are provided, or the file
            is invalid.
    """

    if bool(sql_file) == bool(sql_string):
        raise typer.BadParameter("Provide exactly one of -f/--file or -s/--string.")

    if sql_string is not None:
        return sql_string

    assert sql_file is not None
    if sql_file.suffix.lower() != ".sql":
        raise typer.BadParameter(f"SQL file must have a .sql extension: {sql_file}")
    if not sql_file.is_file():
        raise typer.BadParameter(f"SQL file does not exist: {sql_file}")
    return sql_file.read_text(encoding="utf-8")


def _extractRows(response: StatementResponse) -> tuple[list[str], list[list]]:
    """Pull column names and data rows out of a successful statement response.

    Args:
        response: A succeeded statement response.

    Returns:
        A tuple of (column names, data rows).
    """

    manifest = response.manifest
    result = response.result
    columns = (
        [column.name for column in manifest.schema.columns]
        if manifest is not None and manifest.schema is not None and manifest.schema.columns
        else []
    )
    data = result.data_array if result is not None and result.data_array else []
    return columns, [list(row) for row in data]


def _runSequence(
    client: WorkspaceClient, statements: list[str], warehouse_id: str
) -> tuple[Optional[StatementResponse], Optional[str]]:
    """Run statements in order, like the SQL editor, stopping at the first failure.

    ``USE`` statements are executed (which validates them) and also tracked, so
    the active catalog/schema is passed to every later statement — the
    Statement Execution API keeps no session between calls.

    Args:
        client: The workspace client to run against.
        statements: The statements to run, in order.
        warehouse_id: The serverless warehouse id.

    Returns:
        A tuple of (last statement's response, error). On failure the response
        is ``None`` and the error names the failing statement when there are
        several.
    """

    catalog: Optional[str] = None
    schema: Optional[str] = None
    response: Optional[StatementResponse] = None
    for index, statement in enumerate(statements, start=1):
        response = runStatement(client, statement, warehouse_id, catalog=catalog, schema=schema)
        state = response.status.state if response.status is not None else None
        if state != StatementState.SUCCEEDED:
            detail = (
                response.status.error.message
                if response.status is not None and response.status.error is not None
                else str(state)
            )
            where = f"statement {index}/{len(statements)} " if len(statements) > 1 else ""
            return None, f"{where}{state}: {detail}"

        target = parseUse(statement)
        if target is not None:
            if target.catalog is not None:
                # Switching catalog resets the schema, as USE CATALOG does in SQL.
                catalog, schema = target.catalog, target.schema
            else:
                schema = target.schema
    return response, None


def _runForProfiles(
    profiles: list[str],
    config: AppConfig,
    statements: list[str],
    client_factory: Callable[[str], WorkspaceClient],
) -> list[_ProfileResult]:
    """Execute the statements in each workspace, capturing per-profile failures.

    Each workspace's result is the last statement's result set.

    Args:
        profiles: The validated profile names.
        config: Application configuration.
        statements: The SQL statements to run, in order.
        client_factory: Builds the workspace client for a profile (the default
            uses your profile identity; ``--as-sp`` swaps in a service principal).

    Returns:
        One :class:`_ProfileResult` per profile, in order.
    """

    results: list[_ProfileResult] = []
    for profile in profiles:
        warehouse_name = config.warehouseNameFor(profile)
        try:
            client = client_factory(profile)
            warehouse_id = findWarehouseId(client, warehouse_name)
            if warehouse_id is None:
                results.append(
                    _ProfileResult(
                        profile, error=f"serverless warehouse '{warehouse_name}' not found"
                    )
                )
                continue
            response, error = _runSequence(client, statements, warehouse_id)
            if error is not None:
                results.append(_ProfileResult(profile, error=error))
                continue
            columns, rows = _extractRows(response)
            results.append(_ProfileResult(profile, columns=columns, rows=rows))
        except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
            results.append(_ProfileResult(profile, error=str(error)))
    return results


def _formatNumber(value: float) -> float | int:
    """Render a float as an int when it is integral, else unchanged."""

    return int(value) if value.is_integer() else value


def _columnSum(result: _ProfileResult, column: str) -> tuple[Optional[float], Optional[str]]:
    """Sum a numeric column in a result, returning (sum, error).

    Args:
        result: The workspace result to sum.
        column: The column name to sum.

    Returns:
        A tuple of (sum, error); exactly one is non-``None``.
    """

    if column not in result.columns:
        return None, f"column '{column}' not found"
    index = result.columns.index(column)
    total = 0.0
    for row in result.rows:
        value = row[index]
        if value in (None, ""):
            continue
        try:
            total += float(value)
        except (TypeError, ValueError):
            return None, f"column '{column}' is not numeric"
    return total, None


def _emitResults(results: list[_ProfileResult], config: AppConfig, as_json: bool) -> None:
    """Print each workspace's full result set."""

    if as_json:
        payload = [
            (
                {"workspace": r.profile, "error": r.error}
                if r.error
                else {"workspace": r.profile, "columns": r.columns, "rows": r.rows}
            )
            for r in results
        ]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    for result in results:
        typer.echo(f"\n─── {config.labelFor(result.profile)} ───")
        if result.error:
            typer.secho(f"⚠️ {result.error}", fg=typer.colors.YELLOW)
        elif not result.rows:
            typer.echo("✅ succeeded (no rows returned)")
        else:
            typer.echo(renderTable(result.rows, result.columns, config.table_style))


def _emitSum(results: list[_ProfileResult], column: str, config: AppConfig, as_json: bool) -> None:
    """Print the per-workspace sum of a column plus the grand total."""

    per_profile: list[tuple[str, Optional[float], Optional[str]]] = []
    total = 0.0
    for result in results:
        if result.error:
            per_profile.append((result.profile, None, result.error))
            continue
        value, error = _columnSum(result, column)
        per_profile.append((result.profile, value, error))
        if value is not None:
            total += value

    if as_json:
        sums = [
            (
                {"workspace": profile, "error": error}
                if error is not None
                else {"workspace": profile, "sum": _formatNumber(value or 0.0)}
            )
            for profile, value, error in per_profile
        ]
        typer.echo(
            json.dumps(
                {"column": column, "sums": sums, "total": _formatNumber(total)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    rows: list[list[object]] = []
    for profile, value, error in per_profile:
        rendered = f"⚠️ {error}" if error is not None else _formatNumber(value or 0.0)
        rows.append([config.labelFor(profile), rendered])
    rows.append(["TOTAL", _formatNumber(total)])
    typer.echo()
    typer.echo(renderTable(rows, ["Workspace", f"sum({column})"], config.table_style))


def _emitOut(results: list[_ProfileResult], out_raw: str, config: AppConfig, as_json: bool) -> None:
    """Write combined results to a CSV and report what was written."""

    canonical: list[str] = next((r.columns for r in results if r.error is None and r.columns), [])
    output_path = resolveCsvPath(out_raw)

    combined: list[list] = []
    written_counts: list[tuple[str, Optional[int], Optional[str]]] = []
    for result in results:
        if result.error:
            written_counts.append((result.profile, None, result.error))
            continue
        for row in result.rows:
            combined.append([result.profile, *row])
        written_counts.append((result.profile, len(result.rows), None))

    if canonical:
        writeCsvRows(output_path, ["profile", *canonical], combined)

    if as_json:
        payload = {
            "path": str(output_path) if canonical else None,
            "total_rows": len(combined),
            "results": [
                (
                    {"workspace": profile, "error": error}
                    if error is not None
                    else {"workspace": profile, "rows_written": count}
                )
                for profile, count, error in written_counts
            ],
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    rows = [
        [
            config.labelFor(profile),
            f"⚠️ {error}" if error is not None else str(count),
        ]
        for profile, count, error in written_counts
    ]
    typer.echo()
    typer.echo(renderTable(rows, ["Workspace", "Rows written"], config.table_style))
    if canonical:
        typer.echo(f"\nWrote {len(combined)} rows to {output_path}")
    else:
        typer.secho("\nNo results to write.", fg=typer.colors.YELLOW)


def register(app: typer.Typer) -> None:
    """Register the ``sql`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("sql")
    def sql(
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        sql_file: Optional[Path] = typer.Option(
            None, "-f", "--file", help="Path to a .sql file to execute."
        ),
        sql_string: Optional[str] = typer.Option(
            None, "-s", "--string", help="Literal SQL string to execute."
        ),
        out: Optional[str] = typer.Option(
            None, "--out", help="Write combined results to this CSV path (.csv enforced)."
        ),
        sum_column: Optional[str] = typer.Option(
            None, "--sum", help="Sum this column per workspace and show a grand total."
        ),
        as_sp: Optional[str] = typer.Option(
            None,
            "--as-sp",
            help=f"Run as this service principal (application id); OAuth secret read "
            f"from ${SP_SECRET_ENV_VAR}.",
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Execute SQL across one or more workspaces.

        The input may hold several ``;``-separated statements; they run in order
        in each workspace (stopping at the first failure) and, like the SQL
        editor, only the last statement's results are shown. Requires a serverless SQL warehouse (resolved from the configured
        ``bricks_serverless_warehouse_name``) in each target workspace. By default
        the query runs as your profile identity; with ``--as-sp <application_id>``
        it runs as that service principal (OAuth M2M), reading the client secret
        from ``$SLEEPYBRICKS_SP_SECRET``.

        Args:
            profile_list: Comma-separated list of profiles to run against.
            sql_file: Path to a ``.sql`` file (mutually exclusive with ``-s``).
            sql_string: Literal SQL text (mutually exclusive with ``-f``).
            out: Optional CSV output path; writes all workspaces' rows with a
                leading ``profile`` column.
            sum_column: Optional column to sum per workspace and in total,
                instead of printing rows.
            as_sp: Optional service principal application id to run as.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        if out is not None and sum_column is not None:
            raise typer.BadParameter("Use only one of --out or --sum.")

        config, profiles = bootstrap(profile_list)
        statements = _resolveStatements(sql_file, sql_string)

        client_factory: Callable[[str], WorkspaceClient] = getClient
        if as_sp is not None:
            secret = os.getenv(SP_SECRET_ENV_VAR)
            if not secret:
                typer.secho(
                    f"--as-sp requires the service principal's OAuth secret in "
                    f"${SP_SECRET_ENV_VAR} (it is not read from the command line).\n"
                    f"  export {SP_SECRET_ENV_VAR}='<client-secret>'",
                    fg=typer.colors.RED,
                    err=True,
                )
                raise typer.Exit(1)
            hosts = loadProfileHosts()

            def client_factory(profile: str) -> WorkspaceClient:  # noqa: F811 - SP override
                return getServicePrincipalClient(hosts[profile], as_sp, secret)

        results = _runForProfiles(profiles, config, statements, client_factory)

        if sum_column is not None:
            _emitSum(results, sum_column, config, json_output)
        elif out is not None:
            _emitOut(results, out, config, json_output)
        else:
            _emitResults(results, config, json_output)
