"""``write-secret`` and ``create-scope`` commands for managing secrets."""

from __future__ import annotations

import os

import typer
from databricks.sdk import WorkspaceClient

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.workspace import getClient
from sleepybricks.utils.formatting import emitRows

# The secret value is read from here rather than the command line, so it never
# lands in shell history or the process list (``ps``).
SECRET_ENV_VAR = "SLEEPYBRICKS_SECRET_STAGE"

# Explicit command help so the env-var requirement is front and center (and the
# raw docstring's Args/Returns block isn't shown in --help).
WRITE_SECRET_HELP = f"""Write a secret into an existing scope across one or more workspaces.

The secret VALUE is not passed on the command line — it is read from the
${SECRET_ENV_VAR} environment variable, so it never lands in your shell history
or process listings. Set it first, then run write-secret, e.g.:

\b
  export {SECRET_ENV_VAR}='my-secret-value'
  sleepybricks write-secret my_scope my_key dev,stg

The scope must already exist; if it does not, the matching create-scope command
is suggested."""


def _scopeExists(client: WorkspaceClient, scope_name: str) -> bool:
    """Return whether a secret scope exists in the workspace.

    Args:
        client: The workspace client to query.
        scope_name: The scope name to check.

    Returns:
        ``True`` when the scope is present.
    """

    return any(scope.name == scope_name for scope in client.secrets.list_scopes())


def _parseWriteSecretArgs(parts: list[str]) -> tuple[str, str, str]:
    """Parse the flexible ``write-secret`` positional arguments.

    The secret value is NOT a positional argument; it is read from the
    ``SLEEPYBRICKS_SECRET_STAGE`` environment variable. Supports both the
    three-arg form (``scope key profiles``) and the dotted two-arg form
    (``scope.key profiles``).

    Args:
        parts: Raw positional arguments.

    Returns:
        A tuple of (scope, key, profile_list).

    Raises:
        typer.BadParameter: If the arguments don't match a supported form.
    """

    if len(parts) == 3:
        scope, key, profile_list = parts
        return scope, key, profile_list

    if len(parts) == 2:
        scoped_key, profile_list = parts
        if "." not in scoped_key:
            raise typer.BadParameter(
                "Two-argument form expects '<scope>.<key>', e.g. 'my_scope.my_key'."
            )
        scope, key = scoped_key.split(".", 1)
        if not scope or not key:
            raise typer.BadParameter("Both scope and key are required in '<scope>.<key>'.")
        return scope, key, profile_list

    raise typer.BadParameter(
        "Usage: write-secret <scope> <key> <profiles>  |  "
        "write-secret <scope>.<key> <profiles>  "
        f"(the secret value is read from ${SECRET_ENV_VAR})"
    )


def _readSecretValue() -> str:
    """Read the secret value from the environment, or exit with guidance.

    Returns:
        The secret value.

    Raises:
        typer.Exit: With code 1 when the environment variable is unset/empty.
    """

    value = os.getenv(SECRET_ENV_VAR)
    if not value:
        typer.secho(
            f"No secret found in ${SECRET_ENV_VAR}.\n"
            f"Set it before running write-secret, e.g.:\n"
            f"  export {SECRET_ENV_VAR}='my-secret-value'",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    return value


def register(app: typer.Typer) -> None:
    """Register the secret-management commands.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("write-secret", help=WRITE_SECRET_HELP)
    def writeSecret(
        parts: list[str] = typer.Argument(
            ...,
            help=f"<scope> <key> <profiles>  OR  <scope>.<key> <profiles>  "
            f"(value comes from ${SECRET_ENV_VAR})",
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Write a secret into a scope across one or more workspaces.

        The secret value is read from the ``SLEEPYBRICKS_SECRET_STAGE``
        environment variable (never the command line). The scope must already
        exist; if it does not, the relevant ``create-scope`` command is
        suggested. See :data:`WRITE_SECRET_HELP` for the user-facing help text.

        Args:
            parts: Positional arguments in one of the two supported forms.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        scope_name, secret_key, profile_list = _parseWriteSecretArgs(parts)
        secret_value = _readSecretValue()
        config, profiles = bootstrap(profile_list)

        rows: list[list[str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                if not _scopeExists(client, scope_name):
                    rows.append(
                        [
                            profile,
                            scope_name,
                            secret_key,
                            f"⚠️ scope missing — run: sleepybricks create-scope {scope_name} {profile}",
                        ]
                    )
                    continue
                client.secrets.put_secret(scope_name, secret_key, string_value=secret_value)
                rows.append([profile, scope_name, secret_key, "✅ written"])
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, scope_name, secret_key, f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Scope", "Key", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )

    @app.command("create-scope")
    def createScope(
        scope_name: str = typer.Argument(..., help="Name of the secret scope to create."),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Create a secret scope across one or more workspaces.

        Existing scopes are skipped and reported as already present.

        Args:
            scope_name: The scope name to create.
            profile_list: Comma-separated list of profiles.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        config, profiles = bootstrap(profile_list)

        rows: list[list[str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                if _scopeExists(client, scope_name):
                    rows.append([profile, scope_name, "↩️ already existed"])
                    continue
                client.secrets.create_scope(scope_name)
                rows.append([profile, scope_name, "✅ created"])
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, scope_name, f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Scope", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
