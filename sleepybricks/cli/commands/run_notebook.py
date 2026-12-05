"""``run-notebook`` command: run a notebook ad hoc on your personal cluster."""

from __future__ import annotations

from datetime import timedelta

import typer
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.jobs import NotebookTask, SubmitTask
from databricks.sdk.service.workspace import ObjectType

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.config import getPersonalClusterName
from sleepybricks.core.workspace import findClustersByName, getClient
from sleepybricks.utils.formatting import emitRows

# How long --wait blocks on a single run before giving up on it.
_WAIT_TIMEOUT = timedelta(hours=24)

# Cluster states in which submitting a run will first (re)start the cluster.
_STOPPED_STATES = {"TERMINATED", "TERMINATING"}


def _parseParams(raw: list[str]) -> dict[str, str]:
    """Parse repeated ``--param key=value`` options into a dict.

    Args:
        raw: The raw ``key=value`` strings.

    Returns:
        The parameters, later keys overriding earlier ones.

    Raises:
        typer.BadParameter: If an entry has no ``=`` or an empty key.
    """

    params: dict[str, str] = {}
    for entry in raw:
        key, sep, value = entry.partition("=")
        if not sep or not key.strip():
            raise typer.BadParameter(f"--param expects key=value, got '{entry}'.")
        params[key.strip()] = value
    return params


def _runLink(client: WorkspaceClient, run_id: int) -> str:
    """Return the run's page URL, falling back to a host-built link."""

    try:
        url = client.jobs.get_run(run_id).run_page_url
        if url:
            return url
    except Exception:  # noqa: BLE001 - the link is cosmetic; never fail the run over it
        pass
    return f"{client.config.host.rstrip('/')}/jobs/runs/{run_id}"


def _clusterStateName(cluster: object) -> str:
    """Return a cluster's state as a plain upper-case string ('' if unknown)."""

    state = getattr(cluster, "state", None)
    return str(getattr(state, "value", state) or "").upper()


def _finalStatus(run: object, link: str) -> str:
    """Describe a finished run's outcome."""

    state = getattr(run, "state", None)
    result = getattr(getattr(state, "result_state", None), "value", None)
    message = getattr(state, "state_message", None) or ""
    if result == "SUCCESS":
        return f"✅ succeeded: {link}"
    detail = f" — {message}" if message else ""
    return f"⚠️ {result or 'unknown'}{detail}: {link}"


def register(app: typer.Typer) -> None:
    """Register the ``run-notebook`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("run-notebook")
    def runNotebook(
        notebook_path: str = typer.Argument(
            ..., help="Workspace path of the notebook, e.g. /Users/me@co.com/my_nb."
        ),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        param: list[str] = typer.Option(
            [], "--param", "-p", help="Notebook widget parameter as key=value (repeatable)."
        ),
        wait: bool = typer.Option(
            False, "--wait", help="Block until each run finishes and report its result."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Run a notebook ad hoc on your personal cluster in each workspace.

        Submits a one-time run (no job is created) of the notebook on the cluster
        named ``bricks_personal_cluster_name``, starting the cluster if it is
        stopped. By default it returns once the runs are submitted, printing each
        run's link; ``--wait`` blocks until they finish and reports the outcome.

        Args:
            notebook_path: Workspace path of the notebook.
            profile_list: Comma-separated list of profiles.
            param: ``key=value`` notebook parameters.
            wait: Block until each run finishes.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        params = _parseParams(param)
        cluster_name = getPersonalClusterName()
        config, profiles = bootstrap(profile_list)

        # Submit everywhere first so runs proceed in parallel, then (optionally) wait.
        rows: list[list[str]] = []
        pending: list[tuple[int, WorkspaceClient, object, str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)

                info = client.workspace.get_status(notebook_path)
                if info.object_type != ObjectType.NOTEBOOK:
                    rows.append([profile, "-", "⚠️ not a notebook"])
                    continue

                matches = findClustersByName(client, cluster_name)
                if not matches:
                    rows.append(
                        [
                            profile,
                            "-",
                            f"⚠️ cluster '{cluster_name}' not found — run: "
                            f"sleepybricks update-clusters {profile}",
                        ]
                    )
                    continue
                if len(matches) > 1:
                    typer.secho(
                        f"⚠️ {config.labelFor(profile)}: {len(matches)} clusters named "
                        f"'{cluster_name}'; using the first.",
                        fg=typer.colors.YELLOW,
                        err=True,
                    )
                cluster = matches[0]

                waiter = client.jobs.submit(
                    run_name=f"sleepybricks run-notebook: {notebook_path}",
                    tasks=[
                        SubmitTask(
                            task_key="run_notebook",
                            existing_cluster_id=cluster.cluster_id,
                            notebook_task=NotebookTask(
                                notebook_path=notebook_path,
                                base_parameters=params or None,
                            ),
                        )
                    ],
                )
                run_id = waiter.run_id
                link = _runLink(client, run_id)
                starting = (
                    " (starting cluster)" if _clusterStateName(cluster) in _STOPPED_STATES else ""
                )
                rows.append([profile, str(run_id), f"✅ submitted{starting}: {link}"])
                pending.append((len(rows) - 1, client, waiter, link))
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, "-", f"⚠️ error: {error}"])

        if wait and pending:
            if not json_output:
                typer.echo(f"Waiting for {len(pending)} run(s) to finish…", err=True)
            for index, client, waiter, link in pending:
                try:
                    run = waiter.result(timeout=_WAIT_TIMEOUT)
                    rows[index][2] = _finalStatus(run, link)
                except Exception as error:  # noqa: BLE001 - report per-run failures/timeouts
                    rows[index][2] = f"⚠️ {error}: {link}"

        emitRows(
            rows,
            ["Workspace", "Run ID", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
