"""Databricks credential discovery from ``~/.databrickscfg``.

sleepybricks authenticates by reading profiles from the standard databricks CLI
config file. This module locates that file, validates requested profiles, and
raises :class:`CredentialError` with an actionable message when something is
missing. The CLI layer turns those errors into graceful console output.
"""

from __future__ import annotations

import configparser
import os
from pathlib import Path

# Honors the same override the databricks SDK/CLI uses, so all auth stays in sync.
DATABRICKS_CONFIG_FILE_ENV = "DATABRICKS_CONFIG_FILE"


class CredentialError(Exception):
    """Raised when databricks credentials cannot be resolved."""


def getDatabricksConfigPath() -> Path:
    """Return the path to the databricks config file.

    Returns:
        The resolved config path, honoring the ``DATABRICKS_CONFIG_FILE``
        environment override when set.
    """

    override = os.getenv(DATABRICKS_CONFIG_FILE_ENV)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".databrickscfg"


def loadAvailableProfiles() -> list[str]:
    """Return the profile names defined in the databricks config file.

    Returns:
        A list of profile (section) names.

    Raises:
        CredentialError: If the config file does not exist.
    """

    config_path = getDatabricksConfigPath()
    if not config_path.exists():
        raise CredentialError(
            f"Databricks config not found at {config_path}.\n"
            "sleepybricks authenticates by reading profiles from this file.\n"
            "Create it by running `databricks configure --token` (repeat per workspace), "
            "then retry."
        )

    parser = configparser.ConfigParser()
    parser.read(config_path)
    return list(parser.sections())


def loadProfileHosts() -> dict[str, str]:
    """Return a mapping of profile name to its configured workspace host.

    Returns:
        An ordered mapping of profile (section) name to its ``host`` value
        (empty string when a profile has no host), preserving file order.

    Raises:
        CredentialError: If the config file does not exist.
    """

    config_path = getDatabricksConfigPath()
    if not config_path.exists():
        raise CredentialError(
            f"Databricks config not found at {config_path}.\n"
            "sleepybricks reads workspace profiles from this file.\n"
            "Create it by running `databricks configure --token` (repeat per workspace), "
            "then retry."
        )

    parser = configparser.ConfigParser()
    parser.read(config_path)
    return {section: parser[section].get("host", "") for section in parser.sections()}


def findAccountProfiles() -> list[str]:
    """Return profile names that look like account-level profiles.

    An account profile is identified by its contents — a host at
    ``accounts.<cloud>.databricks.com`` and an ``account_id`` — not by its name.

    Returns:
        The matching profile (section) names, in file order.

    Raises:
        CredentialError: If the config file does not exist.
    """

    config_path = getDatabricksConfigPath()
    if not config_path.exists():
        raise CredentialError(
            f"Databricks config not found at {config_path}.\n"
            "sleepybricks reads profiles from this file.\n"
            "Create it by running `databricks configure` first."
        )

    parser = configparser.ConfigParser()
    parser.read(config_path)
    return [
        section
        for section in parser.sections()
        if parser[section].get("account_id")
        and "accounts." in parser[section].get("host", "").lower()
    ]


def resolveAccountProfile(explicit: str | None) -> str:
    """Resolve which account profile to use.

    Args:
        explicit: A profile name passed on the command line, or ``None`` to
            auto-detect.

    Returns:
        The chosen profile name.

    Raises:
        CredentialError: If auto-detection finds zero or multiple candidates.
    """

    if explicit:
        return explicit

    candidates = findAccountProfiles()
    if not candidates:
        raise CredentialError(
            f"No account profile found in {getDatabricksConfigPath()}.\n"
            "Add a profile whose host is accounts.<cloud>.databricks.com with an "
            "account_id, or pass one explicitly with --profile."
        )
    if len(candidates) > 1:
        raise CredentialError(
            f"Multiple account profiles found: {', '.join(candidates)}.\n"
            "Choose one with --profile."
        )
    return candidates[0]


def parseProfileList(profile_list: str) -> list[str]:
    """Parse a comma-separated profile list into a clean list of names.

    Args:
        profile_list: A comma-separated string such as ``"dev,stg,us"``.

    Returns:
        The parsed, de-whitespaced profile names in order.

    Raises:
        CredentialError: If no profiles are present after parsing.
    """

    profiles = [profile.strip() for profile in profile_list.split(",") if profile.strip()]
    if not profiles:
        raise CredentialError(
            "No profiles provided. Pass a comma-separated list like 'dev,stg,us'."
        )
    return profiles


def resolveProfiles(profile_list: str) -> list[str]:
    """Validate that every requested profile exists in the config file.

    Args:
        profile_list: A comma-separated string of profile names.

    Returns:
        The validated profile names in the order requested.

    Raises:
        CredentialError: If the config is missing or any profile is unknown.
    """

    requested = parseProfileList(profile_list)
    available = loadAvailableProfiles()
    missing = [profile for profile in requested if profile not in available]
    if missing:
        raise CredentialError(
            f"Profile(s) {', '.join(missing)} not found in {getDatabricksConfigPath()}.\n"
            f"Available profiles: {', '.join(available) if available else '(none)'}"
        )
    return requested
