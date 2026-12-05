"""``propagate-file`` command: copy a file from one workspace to others."""

from __future__ import annotations

import typer

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.credentials import CredentialError, resolveProfiles
from sleepybricks.core.workspace import (
    getClient,
    objectLink,
    pathExists,
    readForCopy,
    uploadFile,
)
from sleepybricks.utils.formatting import emitRows


def register(app: typer.Typer) -> None:
    """Register the ``propagate-file`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("propagate-file")
    def propagateFile(
        source_profile: str = typer.Argument(..., help="Profile to read the file FROM."),
        databricks_path: str = typer.Argument(
            ..., help="The file path (same in source and targets; DBFS or workspace)."
        ),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated target profiles, e.g. 'qa,stg'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Copy a file from one workspace to others at the same path.

        Reads ``databricks_path`` from ``source_profile`` and writes it to each
        profile in ``profile_list`` at the same path, overwriting when it already
        exists. Each target reports whether the file was created or overwritten,
        plus a link to the written object (FileStore files link to their
        ``/files/`` URL; other DBFS paths have no link).

        Args:
            source_profile: The profile to read the file from.
            databricks_path: The file path (identical in source and targets).
            profile_list: Comma-separated target profiles.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        if "," in source_profile:
            raise typer.BadParameter("The source must be a single profile.")

        config, targets = bootstrap(profile_list)

        try:
            resolveProfiles(source_profile)
        except CredentialError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from error

        try:
            content, import_format, language = readForCopy(
                getClient(source_profile), databricks_path
            )
        except Exception as error:  # noqa: BLE001 - reading the source is a precondition
            typer.secho(
                f"Failed to read '{databricks_path}' from '{source_profile}': {error}",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1) from error

        if not json_output:
            typer.echo(
                f"Propagating '{databricks_path}' from '{source_profile}' "
                f"to {len(targets)} workspace(s)..."
            )

        rows: list[list[str]] = []
        for profile in targets:
            try:
                client = getClient(profile)
                existed = pathExists(client, databricks_path)
                uploadFile(
                    client,
                    databricks_path,
                    content,
                    import_format=import_format,
                    language=language,
                )
                action = "overwritten" if existed else "created"
                link = objectLink(client.config.host, databricks_path) or "-"
                rows.append([profile, databricks_path, f"✅ {action}", link])
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, databricks_path, f"⚠️ error: {error}", "-"])

        emitRows(
            rows,
            ["Workspace", "Path", "Status", "Link"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
