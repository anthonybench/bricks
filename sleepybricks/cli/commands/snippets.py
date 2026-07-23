"""``snippets`` command: print quick cheat-sheet notes for a topic.

Topics live in ``_SNIPPETS`` (name -> a callable returning text) so new ones can
be added freely. Most topics are static references (``paths``); some read local
config to summarize the user's setup (``workspaces``). No topic hits a workspace
over the network.
"""

from __future__ import annotations

from typing import Callable

import typer

from sleepybricks.core.config import getConfig
from sleepybricks.core.credentials import CredentialError, loadProfileHosts
from sleepybricks.utils.formatting import renderTable

_PATHS = """\
Databricks paths cheat sheet

There are two different filesystems — most confusion comes from mixing them up.

Workspace object tree (notebooks, folders, repos) — plain leading "/":
  /Users/<you@example.com>          your home directory
  /Users/<you@example.com>/my_nb    a notebook you own
  /Shared                           shared workspace folder
  /Repos/<you@example.com>/<repo>   Git folders / Repos
  /Workspace/Users/<you>/...        the same tree, mounted on clusters

DBFS (storage layer):
  dbfs:/...        DBFS URI — use with Spark, dbutils.fs, %fs, the DBFS API
  /dbfs/...        the SAME location as a local file (FUSE) — use with open(), bash
  dbfs:/FileStore  FileStore (also served over HTTP for downloads/images)
  e.g.  dbfs:/FileStore/data.csv  ==  /dbfs/FileStore/data.csv

Unity Catalog Volumes (newer alternative to DBFS/FileStore):
  /Volumes/<catalog>/<schema>/<volume>/...

"dbfs:/" vs "/dbfs/" vs "/":
  dbfs:/path   DBFS URI. Spark / dbutils / %fs / DBFS REST + SDK.
  /dbfs/path   The same path as a real local file on a cluster (open(), shell).
  /path        Context-dependent:
                 - in Spark/dbutils it defaults to the DBFS root  (/x == dbfs:/x)
                 - in the workspace it means the workspace object-tree root
  (note: it's "dbfs:/" — colon after dbfs — not ":dbfs/")

Which do I type?
  notebook / folder / repo     ->  workspace path  (/Users, /Shared, /Repos)
  Spark / dbutils / %fs        ->  dbfs:/...
  open() / bash on a cluster   ->  /dbfs/...
"""


def _paths() -> str:
    """Return the static paths cheat sheet."""

    return _PATHS


def _cloudAndRegion(host: str) -> tuple[str, str]:
    """Best-effort derive the cloud and region from a workspace host URL.

    Cloud is inferred from the hostname suffix; region is generally not encoded
    in databricks URLs, so it is returned as ``-`` when it can't be determined.

    Args:
        host: The workspace host URL.

    Returns:
        A tuple of (cloud, region), each ``-`` when unknown.
    """

    lowered = host.lower()
    if "azuredatabricks.net" in lowered:
        cloud = "azure"
    elif "gcp.databricks.com" in lowered:
        cloud = "gcp"
    elif "cloud.databricks.com" in lowered:
        cloud = "aws"
    else:
        cloud = "-"
    return cloud, "-"


def _workspaces() -> str:
    """Summarize the configured workspaces as a table.

    Reads profiles and hosts from ``~/.databrickscfg`` and display names from the
    shared sleepy config. Cloud is derived from each host; region is best-effort.

    Returns:
        The rendered table.

    Raises:
        CredentialError: If the databricks config file is missing.
    """

    config = getConfig()
    hosts = loadProfileHosts()
    rows: list[list[str]] = []
    for profile, host in hosts.items():
        cloud, region = _cloudAndRegion(host)
        rows.append(
            [
                config.display_names.get(profile, "-"),
                profile,
                host or "-",
                cloud,
                region,
            ]
        )
    return renderTable(
        rows,
        ["Display Name", "Profile", "URL", "Cloud", "Region"],
        config.table_style,
    )


# Registry of topic name -> renderer. Add new topics here.
_SNIPPETS: dict[str, Callable[[], str]] = {
    "paths": _paths,
    "workspaces": _workspaces,
}


def register(app: typer.Typer) -> None:
    """Register the ``snippets`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("snippets")
    def snippets(
        name: str = typer.Argument(..., help="Topic to print: 'paths' or 'workspaces'."),
    ) -> None:
        """Print quick cheat-sheet notes for a topic.

        Args:
            name: The topic to print.

        Returns:
            None.

        Raises:
            typer.Exit: With code 1 when the topic is unknown.
        """

        renderer = _SNIPPETS.get(name)
        if renderer is None:
            available = ", ".join(sorted(_SNIPPETS))
            typer.secho(
                f"Unknown snippet '{name}'. Available topics: {available}",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1)

        try:
            typer.echo(renderer())
        except CredentialError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from error
