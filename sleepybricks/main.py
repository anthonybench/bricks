"""CLI entrypoint for the sleepybricks application."""

import sys

import typer

from sleepybricks.cli.commands import registerCommands
from sleepybricks.core.logging import configureLogging
from sleepybricks.core.version import printVersion, wantsVersion

app = typer.Typer(
    add_completion=False,
    help=(
        "Run databricks operations across multiple workspaces from one terse CLI. "
        "Pass -v/--version anywhere to print the version."
    ),
)

configureLogging()
registerCommands(app)


def main() -> None:
    """Run the sleepybricks CLI application.

    ``-v``/``--version`` is honored before Typer parses, so it works even when it
    appears among a subcommand's arguments; the rest of the command is ignored.
    """

    if wantsVersion(sys.argv[1:]):
        printVersion()
        return
    app()


if __name__ == "__main__":
    main()
