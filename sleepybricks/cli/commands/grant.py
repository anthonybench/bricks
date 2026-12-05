"""``grant`` command: grant Unity Catalog privileges to a principal everywhere."""

from __future__ import annotations

import json
from enum import Enum
from typing import Optional

import typer
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.config import AppConfig
from sleepybricks.core.grants import (
    UnityObject,
    buildGrantStatements,
    parseUnityObject,
)
from sleepybricks.core.workspace import findWarehouseId, getClient, runStatement
from sleepybricks.utils.formatting import emitRows

# Unity Catalog auto-creates ``information_schema`` in every catalog; it is
# system-managed, so a catalog-wide grant skips it rather than erroring on it.
_SKIP_SCHEMAS = {"information_schema"}


class PrincipalType(str, Enum):
    """The kind of principal a grant targets."""

    user = "user"
    group = "group"
    sp = "sp"


class Access(str, Enum):
    """The access level to grant (maps to a table-level privilege set)."""

    read = "read"
    write = "write"
    all = "all"
    manage = "manage"


def _resolveSchemaTables(client: WorkspaceClient, obj: UnityObject) -> dict[str, list[str]]:
    """Expand an object into the schemas and tables the grant should cover.

    A table-level object needs no lookups; a schema-level object lists that
    schema's tables; a catalog-level object lists every (non-system) schema and
    each one's tables.

    Args:
        client: The workspace client to enumerate through.
        obj: The parsed object to expand.

    Returns:
        Mapping of schema name to the table names in scope.
    """

    if obj.table is not None:
        assert obj.schema is not None
        return {obj.schema: [obj.table]}

    if obj.schema is not None:
        tables = [
            table.name
            for table in client.tables.list(catalog_name=obj.catalog, schema_name=obj.schema)
        ]
        return {obj.schema: tables}

    schema_tables: dict[str, list[str]] = {}
    for schema in client.schemas.list(catalog_name=obj.catalog):
        if schema.name in _SKIP_SCHEMAS:
            continue
        schema_tables[schema.name] = [
            table.name
            for table in client.tables.list(catalog_name=obj.catalog, schema_name=schema.name)
        ]
    return schema_tables


def _runStatements(
    client: WorkspaceClient, statements: list[str], warehouse_id: str
) -> Optional[str]:
    """Execute grant statements in order, stopping at the first failure.

    Args:
        client: The workspace client to run against.
        statements: The ``GRANT`` statements to execute.
        warehouse_id: The serverless warehouse id to run on.

    Returns:
        ``None`` when every statement succeeded, otherwise a message describing
        the first failure.
    """

    for statement in statements:
        response = runStatement(client, statement, warehouse_id)
        state = response.status.state if response.status is not None else None
        if state != StatementState.SUCCEEDED:
            detail = (
                response.status.error.message
                if response.status is not None and response.status.error is not None
                else str(state)
            )
            return f"{detail} (on: {statement})"
    return None


def _tableCount(schema_tables: dict[str, list[str]]) -> int:
    """Return the total number of tables across all schemas in scope."""

    return sum(len(tables) for tables in schema_tables.values())


def _emitDryRun(
    plans: list[tuple[str, list[str], Optional[str]]], config: AppConfig, as_json: bool
) -> None:
    """Print the statements that would run per workspace, without executing them."""

    if as_json:
        payload = [
            (
                {"workspace": profile, "error": error}
                if error is not None
                else {"workspace": profile, "statements": statements}
            )
            for profile, statements, error in plans
        ]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    for profile, statements, error in plans:
        typer.echo(f"\n─── {config.labelFor(profile)} ───")
        if error is not None:
            typer.secho(f"⚠️ {error}", fg=typer.colors.YELLOW)
            continue
        for statement in statements:
            typer.echo(statement)


def register(app: typer.Typer) -> None:
    """Register the ``grant`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("grant")
    def grant(
        principal_type: PrincipalType = typer.Argument(
            ..., help="Kind of principal: user, group, or sp."
        ),
        principal: str = typer.Argument(
            ..., help="User email, group display name, or service-principal application id."
        ),
        access: Access = typer.Argument(..., help="Access level: read, write, all, or manage."),
        object_name: str = typer.Argument(
            ...,
            metavar="OBJECT",
            help="Unity Catalog name: catalog, catalog.schema, or catalog.schema.table.",
        ),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        dry_run: bool = typer.Option(
            False, "--dry-run", help="Print the GRANT statements without executing them."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Grant Unity Catalog privileges to a principal across workspaces.

        The object's granularity decides the blast radius: a table grants on that
        table; a schema grants on every table in it; a catalog grants on every
        table in every (non-system) schema. In all cases the prerequisite
        ``USE_CATALOG`` / ``USE_SCHEMA`` traversal grants are issued too. Use
        ``--dry-run`` to preview the exact statements before running them.

        Args:
            principal_type: Kind of principal (user, group, sp).
            principal: The principal to grant to.
            access: Access level (read, write, all, manage).
            object_name: The Unity Catalog object to grant on.
            profile_list: Comma-separated list of profiles.
            dry_run: Print the statements without executing them.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        try:
            obj = parseUnityObject(object_name)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error

        if principal_type is PrincipalType.user and "@" not in principal:
            raise typer.BadParameter("A 'user' principal must be an email address.")

        config, profiles = bootstrap(profile_list)

        if not json_output and not dry_run:
            typer.echo(
                f"Granting {access.value} on {object_name} to "
                f"{principal_type.value} '{principal}'…"
            )

        if dry_run:
            plans: list[tuple[str, list[str], Optional[str]]] = []
            for profile in profiles:
                try:
                    client = getClient(profile)
                    schema_tables = _resolveSchemaTables(client, obj)
                    statements = buildGrantStatements(
                        obj.catalog, schema_tables, principal, access.value
                    )
                    plans.append((profile, statements, None))
                except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                    plans.append((profile, [], str(error)))
            _emitDryRun(plans, config, json_output)
            return

        rows: list[list[object]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                warehouse_name = config.warehouseNameFor(profile)
                warehouse_id = findWarehouseId(client, warehouse_name)
                if warehouse_id is None:
                    rows.append(
                        [profile, "-", "-", f"⚠️ serverless warehouse '{warehouse_name}' not found"]
                    )
                    continue

                schema_tables = _resolveSchemaTables(client, obj)
                statements = buildGrantStatements(
                    obj.catalog, schema_tables, principal, access.value
                )
                error = _runStatements(client, statements, warehouse_id)
                status = "✅ granted" if error is None else f"⚠️ {error}"
                rows.append(
                    [profile, str(_tableCount(schema_tables)), str(len(statements)), status]
                )
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, "-", "-", f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Tables", "Statements", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
