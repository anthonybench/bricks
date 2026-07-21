"""``dash-links`` command: find dashboard links across workspaces."""

from __future__ import annotations

import typer

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.workspace import getClient
from sleepybricks.utils.formatting import emitRows


def _buildLink(host: str, dashboard_id: str) -> str:
    """Build the published link for a lakeview dashboard.

    Args:
        host: The workspace host URL.
        dashboard_id: The dashboard id.

    Returns:
        The published dashboard URL.
    """

    return f"{host.rstrip('/')}/dashboardsv3/{dashboard_id}/published"


def register(app: typer.Typer) -> None:
    """Register the ``dash-links`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("dash-links")
    def dashLinks(
        dashboard_name: str = typer.Argument(..., help="Case-sensitive dashboard name to match."),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Fetch published links for a dashboard across one or more workspaces.

        Dashboard names are not unique in databricks; the first match in each
        workspace is used and a warning is shown when duplicates exist.

        Args:
            dashboard_name: Case-sensitive dashboard display name.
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
                matches = [
                    dashboard
                    for dashboard in client.lakeview.list()
                    if dashboard.display_name == dashboard_name
                ]
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, f"⚠️ error: {error}"])
                continue

            if not matches:
                rows.append([profile, "(not found)"])
                continue

            if len(matches) > 1:
                typer.secho(
                    f"⚠️ {config.labelFor(profile)}: found {len(matches)} dashboards named "
                    f"'{dashboard_name}'; using the first.",
                    fg=typer.colors.YELLOW,
                    err=True,
                )

            first = matches[0]
            rows.append([profile, _buildLink(client.config.host, first.dashboard_id)])

        if not json_output:
            typer.echo(f"\n✨ {dashboard_name} ✨")
        emitRows(
            rows,
            ["Workspace", "Link"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
