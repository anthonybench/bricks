"""``update-clusters`` command: ensure a pinned personal cluster per workspace."""

from __future__ import annotations

import typer
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.compute import DataSecurityMode

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.config import getClusterSettings
from sleepybricks.core.workspace import getClient
from sleepybricks.utils.formatting import emitRows


def _findPolicyId(client: WorkspaceClient, policy_name: str) -> str | None:
    """Return the id of the cluster policy matching a name, if present.

    Args:
        client: The workspace client to query.
        policy_name: The exact policy name to find.

    Returns:
        The policy id, or ``None`` when no policy matches.
    """

    for policy in client.cluster_policies.list():
        if policy.name == policy_name:
            return policy.policy_id
    return None


def _findClustersByName(client: WorkspaceClient, cluster_name: str) -> list:
    """Return all clusters whose name matches exactly.

    Args:
        client: The workspace client to query.
        cluster_name: The exact cluster name to match.

    Returns:
        A list of matching cluster details.
    """

    return [cluster for cluster in client.clusters.list() if cluster.cluster_name == cluster_name]


def _createPersonalCluster(
    client: WorkspaceClient,
    cluster_name: str,
    policy_id: str,
    spark_version: str,
    single_user_name: str,
) -> str:
    """Create a single-node, single-user interactive cluster from the policy.

    The cluster is defined primarily by its policy: with
    ``apply_policy_default_values=True`` the policy supplies node type,
    autotermination, tags, and the single-node spark conf
    (``spark.databricks.cluster.profile: singleNode``). sleepybricks only pins
    the runtime to the latest LTS and assigns single-user ownership, passing
    ``num_workers=0`` for the classic single-node shape. Notably it does NOT
    pass ``is_single_node`` (that field requires the newer ``kind`` cluster
    form) or ``node_type_id`` (so the policy's default node type wins).

    Args:
        client: The workspace client.
        cluster_name: The cluster name.
        policy_id: The cluster policy id to apply.
        spark_version: The runtime (spark) version key.
        single_user_name: The user the cluster is assigned to.

    Returns:
        The new cluster id.
    """

    waiter = client.clusters.create(
        cluster_name=cluster_name,
        spark_version=spark_version,
        policy_id=policy_id,
        apply_policy_default_values=True,
        num_workers=0,
        data_security_mode=DataSecurityMode.SINGLE_USER,
        single_user_name=single_user_name,
    )
    return waiter.cluster_id


def register(app: typer.Typer) -> None:
    """Register the ``update-clusters`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("update-clusters")
    def updateClusters(
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Ensure a pinned, latest-LTS personal cluster exists in each workspace.

        The cluster is named ``bricks_personal_cluster_name`` and uses the
        ``bricks_personal_cluster_policy`` policy (both from sleepyconfig). If it
        is missing it is created and pinned; if it exists on an old runtime it is
        unpinned, torn down, and rebuilt on the latest LTS; otherwise it is
        (re)pinned to guarantee it stays pinned.

        Args:
            profile_list: Comma-separated list of profiles.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        cluster_name, policy_name = getClusterSettings()
        config, profiles = bootstrap(profile_list)

        rows: list[list[str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                single_user = client.current_user.me().user_name
                latest_lts = client.clusters.select_spark_version(
                    long_term_support=True, latest=True
                )

                policy_id = _findPolicyId(client, policy_name)
                if policy_id is None:
                    rows.append([profile, "-", f"⚠️ policy '{policy_name}' not found"])
                    continue

                matches = _findClustersByName(client, cluster_name)
                if len(matches) > 1:
                    typer.secho(
                        f"⚠️ {config.labelFor(profile)}: {len(matches)} clusters named "
                        f"'{cluster_name}'; using the first.",
                        fg=typer.colors.YELLOW,
                        err=True,
                    )

                if not matches:
                    cluster_id = _createPersonalCluster(
                        client, cluster_name, policy_id, latest_lts, single_user
                    )
                    client.clusters.pin(cluster_id)
                    rows.append([profile, cluster_id, "✅ created + pinned"])
                    continue

                cluster = matches[0]
                if cluster.spark_version != latest_lts:
                    client.clusters.unpin(cluster.cluster_id)
                    client.clusters.permanent_delete(cluster.cluster_id)
                    cluster_id = _createPersonalCluster(
                        client, cluster_name, policy_id, latest_lts, single_user
                    )
                    client.clusters.pin(cluster_id)
                    rows.append(
                        [
                            profile,
                            cluster_id,
                            f"✅ rebuilt to {latest_lts} (was {cluster.spark_version})",
                        ]
                    )
                else:
                    client.clusters.pin(cluster.cluster_id)
                    rows.append(
                        [profile, cluster.cluster_id, f"↩️ up to date ({latest_lts}) + pinned"]
                    )
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, "-", f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Cluster ID", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
