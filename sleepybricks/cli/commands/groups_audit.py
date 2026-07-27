"""``groups-audit`` command: audit account-level groups and their users."""

from __future__ import annotations

import json
from typing import Optional

import typer
from databricks.sdk import AccountClient

from sleepybricks.core.config import getConfig
from sleepybricks.core.credentials import CredentialError, resolveAccountProfile
from sleepybricks.core.workspace import getAccountClient
from sleepybricks.utils.formatting import renderTable

# Groups always excluded from the audit. "account users" is the built-in
# all-users group — it contains everyone, so it adds no auditing signal.
_EXCLUDED_GROUPS = {"account users"}


def _collectGroups(client: AccountClient) -> list[tuple[object, list]]:
    """Return each account group paired with its member users.

    The account groups *list* endpoint does not reliably expand members, so each
    group is re-fetched with ``groups.get`` (which returns the full resource
    including members). Members that are not users (service principals, nested
    groups) are dropped, since the audit reports user email / display name /
    active state. User members are resolved from the account users list, with a
    per-member ``users.get`` fallback so nothing is silently dropped.

    Args:
        client: The account client to query.

    Returns:
        A list of (group, member users) tuples.
    """

    users_by_id = {user.id: user for user in client.users.list()}
    collected: list[tuple[object, list]] = []
    for group in client.groups.list():
        if (group.display_name or "").strip().lower() in _EXCLUDED_GROUPS:
            continue
        full_group = client.groups.get(group.id)
        member_users = []
        for member in full_group.members or []:
            is_user = (member.ref or "").startswith("Users/") or member.value in users_by_id
            if not is_user:
                continue
            user = users_by_id.get(member.value)
            if user is None:
                try:
                    user = client.users.get(member.value)
                except Exception:  # noqa: BLE001 - unresolvable member -> skip
                    continue
            member_users.append(user)
        collected.append((full_group, member_users))
    return collected


def _selectUsers(users: list, inactive_only: bool, emails: set[str] | None) -> list:
    """Filter and sort a group's users for display.

    Args:
        users: The group's member users.
        inactive_only: When ``True``, keep only inactive users.
        emails: When provided, keep only users whose email is in this set
            (compared case-insensitively).

    Returns:
        The selected users, sorted by email.
    """

    selected = list(users)
    if emails is not None:
        selected = [user for user in selected if (user.user_name or "").lower() in emails]
    if inactive_only:
        selected = [user for user in selected if not bool(user.active)]
    return sorted(selected, key=lambda user: (user.user_name or ""))


def register(app: typer.Typer) -> None:
    """Register the ``groups-audit`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("groups-audit")
    def groupsAudit(
        account_profile: Optional[str] = typer.Option(
            None,
            "--profile",
            help="Account profile in ~/.databrickscfg (auto-detected when omitted).",
        ),
        inactive: bool = typer.Option(
            False,
            "--inactive",
            help="Show only inactive users (candidates for removal).",
        ),
        users: Optional[str] = typer.Option(
            None,
            "--users",
            help="Comma-separated emails; show only these users, and only groups that contain them.",
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of tables."),
    ) -> None:
        """Audit account-level groups and their users.

        Lists each account group with its member users (email, display name,
        active). Unlike the per-workspace commands this is account-scoped, so it
        takes no profile list. The account profile is auto-detected from
        ~/.databrickscfg (a section with an accounts host + account_id) unless
        ``--profile`` is given. With ``--inactive`` it shows only inactive users
        (likely former employees). With ``--users`` it shows only the given users.
        Either filter also hides groups left with no matching users.

        Args:
            account_profile: Optional account profile to authenticate with.
            inactive: Show only inactive users.
            users: Optional comma-separated emails to filter to.
            json_output: Emit JSON instead of tables.

        Returns:
            None.
        """

        config = getConfig()

        emails: set[str] | None = None
        if users is not None:
            emails = {email.strip().lower() for email in users.split(",") if email.strip()}
            if not emails:
                raise typer.BadParameter("--users needs at least one email.")

        # Any active filter hides groups that end up empty; a plain audit shows all.
        skip_empty = inactive or emails is not None

        try:
            profile = resolveAccountProfile(account_profile)
        except CredentialError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from error

        if account_profile is None and not json_output:
            typer.secho(f"Using account profile '{profile}'.", fg=typer.colors.CYAN, err=True)

        try:
            client = getAccountClient(profile)
            groups = _collectGroups(client)
        except Exception as error:  # noqa: BLE001 - surface any account/auth error
            typer.secho(
                f"Failed to query the account API with profile '{profile}': {error}\n"
                "Confirm it's an account profile (host accounts.<cloud>.databricks.com with an "
                "account_id) and that its principal has account access.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1) from error

        groups = sorted(groups, key=lambda pair: (pair[0].display_name or ""))

        if json_output:
            payload = []
            for group, group_users in groups:
                members = _selectUsers(group_users, inactive, emails)
                if skip_empty and not members:
                    continue
                payload.append(
                    {
                        "group": group.display_name,
                        "members": [
                            {
                                "email": user.user_name,
                                "display_name": user.display_name,
                                "active": bool(user.active),
                            }
                            for user in members
                        ],
                    }
                )
            typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        shown = 0
        for group, group_users in groups:
            members = _selectUsers(group_users, inactive, emails)
            if skip_empty and not members:
                continue
            shown += 1
            rows = [
                [user.user_name or "-", user.display_name or "-", bool(user.active)]
                for user in members
            ]
            typer.echo(f"\n=== {group.display_name} ({len(rows)}) ===")
            typer.echo(renderTable(rows, ["Email", "Display Name", "Active"], config.table_style))

        if shown == 0:
            if emails is not None:
                typer.echo("No groups contain the requested users.")
            elif inactive:
                typer.echo("No inactive users found.")
            else:
                typer.echo("No account groups found.")
