"""``create-workspace-folder`` command: make a workspace folder everywhere."""

from __future__ import annotations

import typer
from databricks.sdk.errors import NotFound

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.workspace import getClient
from sleepybricks.utils.formatting import emitRows


def _normalizePath(folder_name: str) -> str:
    """Normalize a folder name into an absolute workspace path.

    Args:
        folder_name: The folder name or path provided by the user.

    Returns:
        An absolute workspace path beginning with ``/``.
    """

    folder_name = folder_name.strip()
    return folder_name if folder_name.startswith("/") else f"/{folder_name}"


def register(app: typer.Typer) -> None:
    """Register the ``create-workspace-folder`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("create-workspace-folder")
    def createWorkspaceFolder(
        folder_name: str = typer.Argument(..., help="Folder path under the workspace root."),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Create a workspace folder across one or more workspaces.

        Existing folders are skipped and reported as already present.

        Args:
            folder_name: The folder path to create (``/`` prefixed if omitted).
            profile_list: Comma-separated list of profiles.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        config, profiles = bootstrap(profile_list)
        path = _normalizePath(folder_name)

        rows: list[list[str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                try:
                    client.workspace.get_status(path)
                    rows.append([profile, path, "↩️ already existed"])
                    continue
                except NotFound:
                    pass
                client.workspace.mkdirs(path)
                rows.append([profile, path, "✅ created"])
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, path, f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Path", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
