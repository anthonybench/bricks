"""Lightweight fakes for the databricks ``WorkspaceClient`` used in tests."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ObjectType


class _FakeSecrets:
    def __init__(self, scopes: list[str]) -> None:
        self._scopes = list(scopes)
        self.put_calls: list[tuple[str, str, str | None]] = []
        self.created: list[str] = []

    def list_scopes(self):
        return [SimpleNamespace(name=name) for name in self._scopes]

    def create_scope(self, scope: str) -> None:
        self.created.append(scope)
        self._scopes.append(scope)

    def put_secret(self, scope: str, key: str, *, string_value: str | None = None) -> None:
        self.put_calls.append((scope, key, string_value))


class _FakeWorkspace:
    def __init__(
        self,
        existing: list[str],
        contents: dict[str, bytes],
        notebooks: dict[str, tuple[bytes, object]],
    ) -> None:
        self._existing = set(existing)
        self._contents = dict(contents)  # plain files: path -> bytes
        self._notebooks = dict(notebooks)  # notebooks: path -> (bytes, language)
        self.made: list[str] = []
        self.uploaded: list[tuple[str, bool]] = []
        self.upload_formats: list[tuple[str, object, object]] = []

    def get_status(self, path: str):
        if path in self._notebooks:
            return SimpleNamespace(
                path=path, object_type=ObjectType.NOTEBOOK, language=self._notebooks[path][1]
            )
        if path in self._contents:
            return SimpleNamespace(path=path, object_type=ObjectType.FILE, language=None)
        if path in self._existing:
            return SimpleNamespace(path=path, object_type=ObjectType.DIRECTORY, language=None)
        raise NotFound(f"{path} not found")

    def mkdirs(self, path: str) -> None:
        self.made.append(path)
        self._existing.add(path)

    def upload(self, path: str, content, *, format=None, language=None, overwrite: bool = False):
        self.uploaded.append((path, overwrite))
        self.upload_formats.append((path, format, language))

    def download(self, path: str, *, format=None):
        if path in self._notebooks:
            return BytesIO(self._notebooks[path][0])
        if path in self._contents:
            return BytesIO(self._contents[path])
        raise NotFound(f"{path} not found")


class _FakeDbfs:
    def __init__(self, contents: dict[str, bytes]) -> None:
        self._contents = dict(contents)
        self.uploaded: list[tuple[str, bool]] = []

    def get_status(self, path: str):
        if path in self._contents:
            return SimpleNamespace(path=path)
        raise NotFound(f"{path} not found")

    def upload(self, path: str, src, *, overwrite: bool = False) -> None:
        self.uploaded.append((path, overwrite))

    def download(self, path: str):
        if path not in self._contents:
            raise NotFound(f"{path} not found")
        return BytesIO(self._contents[path])


class _FakeLakeview:
    def __init__(self, dashboards: list[SimpleNamespace]) -> None:
        self._dashboards = dashboards

    def list(self):
        return iter(self._dashboards)


class _FakeJobs:
    def __init__(self, jobs: list[SimpleNamespace]) -> None:
        self._jobs = jobs
        self.run_calls: list[int] = []
        self.submitted: list[dict] = []
        self.result_state = "SUCCESS"

    def list(self, *, name: str | None = None):
        # Mirror the server-side name filter loosely; the command applies the
        # exact, case-sensitive match itself.
        if name is None:
            return iter(self._jobs)
        return iter(job for job in self._jobs if job.settings and job.settings.name == name)

    def run_now(self, job_id: int):
        self.run_calls.append(job_id)
        return SimpleNamespace(run_id=9000 + len(self.run_calls))

    def submit(self, *, run_name: str, tasks: list):
        self.submitted.append({"run_name": run_name, "tasks": tasks})
        run_id = 7000 + len(self.submitted)
        final = SimpleNamespace(
            run_id=run_id,
            state=SimpleNamespace(
                result_state=SimpleNamespace(value=self.result_state), state_message=None
            ),
        )
        return SimpleNamespace(run_id=run_id, result=lambda timeout=None: final)

    def get_run(self, run_id: int):
        return SimpleNamespace(run_page_url=f"https://example.cloud.databricks.com/runs/{run_id}")


class _FakeCurrentUser:
    def __init__(self, user_name: str) -> None:
        self._user_name = user_name

    def me(self):
        return SimpleNamespace(user_name=self._user_name)


class _FakeClusterPolicies:
    def __init__(self, policies: list[SimpleNamespace]) -> None:
        self._policies = policies

    def list(self):
        return iter(self._policies)


class _FakeClusters:
    def __init__(self, clusters: list[SimpleNamespace], latest_lts: str, default_zone: str) -> None:
        self._clusters = clusters
        self._latest_lts = latest_lts
        self._default_zone = default_zone
        self.pinned: list[str] = []
        self.unpinned: list[str] = []
        self.permanently_deleted: list[str] = []
        self.created: list[dict] = []
        self._next_id = 0

    def list(self):
        return iter(self._clusters)

    def list_zones(self):
        return SimpleNamespace(default_zone=self._default_zone, zones=[self._default_zone])

    def select_spark_version(self, long_term_support: bool = False, latest: bool = True) -> str:
        return self._latest_lts

    def select_node_type(self, **kwargs) -> str:
        return "Standard_DS3_v2"

    def create(self, *, cluster_name: str, spark_version: str, **kwargs):
        self._next_id += 1
        cluster_id = f"new-{self._next_id}"
        self.created.append(
            {"cluster_name": cluster_name, "spark_version": spark_version, **kwargs}
        )
        return SimpleNamespace(cluster_id=cluster_id)

    def pin(self, cluster_id: str) -> None:
        self.pinned.append(cluster_id)

    def unpin(self, cluster_id: str) -> None:
        self.unpinned.append(cluster_id)

    def permanent_delete(self, cluster_id: str) -> None:
        self.permanently_deleted.append(cluster_id)


class FakeClient:
    """A configurable stand-in for ``WorkspaceClient``."""

    def __init__(
        self,
        *,
        host: str = "https://example.cloud.databricks.com",
        scopes: list[str] | None = None,
        folders: list[str] | None = None,
        dashboards: list[SimpleNamespace] | None = None,
        jobs: list[SimpleNamespace] | None = None,
        clusters: list[SimpleNamespace] | None = None,
        policies: list[SimpleNamespace] | None = None,
        user_name: str = "me@example.com",
        latest_lts: str = "15.4.x-scala2.12",
        default_zone: str = "us-west-2a",
        workspace_files: dict[str, bytes] | None = None,
        workspace_notebooks: dict[str, tuple[bytes, object]] | None = None,
        dbfs_files: dict[str, bytes] | None = None,
    ) -> None:
        self.config = SimpleNamespace(host=host)
        self.secrets = _FakeSecrets(scopes or [])
        self.workspace = _FakeWorkspace(
            folders or [], workspace_files or {}, workspace_notebooks or {}
        )
        self.dbfs = _FakeDbfs(dbfs_files or {})
        self.lakeview = _FakeLakeview(dashboards or [])
        self.jobs = _FakeJobs(jobs or [])
        self.current_user = _FakeCurrentUser(user_name)
        self.cluster_policies = _FakeClusterPolicies(policies or [])
        self.clusters = _FakeClusters(clusters or [], latest_lts, default_zone)


class _FakeAccountUsers:
    def __init__(self, users: list[SimpleNamespace]) -> None:
        self._users = users

    def list(self):
        return iter(self._users)

    def get(self, id: str):
        return next(user for user in self._users if user.id == id)


class _FakeAccountGroups:
    def __init__(self, groups: list[SimpleNamespace]) -> None:
        self._groups = groups

    def list(self):
        # Mirror the real account API: the list endpoint omits members, so the
        # command must re-fetch each group with get() to see them.
        return iter(
            SimpleNamespace(id=group.id, display_name=group.display_name, members=None)
            for group in self._groups
        )

    def get(self, id: str):
        return next(group for group in self._groups if group.id == id)


class FakeAccountClient:
    """A configurable stand-in for ``AccountClient``."""

    def __init__(
        self,
        *,
        users: list[SimpleNamespace] | None = None,
        groups: list[SimpleNamespace] | None = None,
    ) -> None:
        self.users = _FakeAccountUsers(users or [])
        self.groups = _FakeAccountGroups(groups or [])


def dashboard(display_name: str, dashboard_id: str) -> SimpleNamespace:
    """Build a fake lakeview dashboard object."""

    return SimpleNamespace(display_name=display_name, dashboard_id=dashboard_id)


def accountUser(user_name: str, display_name: str, active: bool, user_id: str) -> SimpleNamespace:
    """Build a fake account user (SCIM ``User``)."""

    return SimpleNamespace(
        id=user_id, user_name=user_name, display_name=display_name, active=active
    )


def accountGroup(
    display_name: str, member_ids: list[str], group_id: str = "g-1"
) -> SimpleNamespace:
    """Build a fake account group whose members reference user ids."""

    members = [SimpleNamespace(value=mid, ref=f"Users/{mid}", display=None) for mid in member_ids]
    return SimpleNamespace(id=group_id, display_name=display_name, members=members)


def job(name: str, job_id: int) -> SimpleNamespace:
    """Build a fake job object."""

    return SimpleNamespace(job_id=job_id, settings=SimpleNamespace(name=name))


def cluster(
    name: str, spark_version: str, cluster_id: str = "c-1", state: str = "RUNNING"
) -> SimpleNamespace:
    """Build a fake cluster-details object."""

    return SimpleNamespace(
        cluster_name=name,
        cluster_id=cluster_id,
        spark_version=spark_version,
        state=SimpleNamespace(value=state),
    )


def policy(name: str, policy_id: str = "p-1") -> SimpleNamespace:
    """Build a fake cluster-policy object."""

    return SimpleNamespace(name=name, policy_id=policy_id)
