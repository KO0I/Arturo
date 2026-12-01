"""The familiar ano commands, dispatched through a project's selected target."""

import argparse
from pathlib import Path
import sys

from ano import __version__
from ano.exc import Abort
from ano.execution import execute
from ano.project import Project
from ano.scaffold import initialize, templates


def _variable(value):
    name, separator, content = value.partition("=")
    if not separator or not name:
        raise argparse.ArgumentTypeError("Expected NAME=VALUE")
    return name, content


def _baud(value):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number <= 0:
        raise argparse.ArgumentTypeError("Baud rate must be a positive integer")
    return str(number)


def parser():
    root = argparse.ArgumentParser(prog="ano", description="One workflow for your embedded toolchains.")
    root.add_argument("--version", action="version", version=f"ano {__version__}")
    root.add_argument("-C", "--project", type=Path, default=Path.cwd(), help="Project directory")
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a project with native SDK sources")
    init.add_argument("directory", nargs="?", default=".", type=Path)
    init.add_argument("--template", choices=templates(), default="arduino")
    listing = commands.add_parser("targets", help="List configured targets and their actions")
    version = commands.add_parser("version", help="Show Arturo's version")
    migration = commands.add_parser("migrate", help="Convert ano.ini or ano.toml to ano.yaml")
    migration.add_argument("source", nargs="?", help="Source config, relative to the project (defaults to ano.toml when present, otherwise ano.ini)")
    migration.add_argument("--config", action="append", default=[], metavar="PATH", help="Earlier config to merge (repeatable, in precedence order)")
    migration.add_argument("--fqbn", help="Explicit Arduino board identifier, including any board options")
    migration.add_argument("-t", "--target", help="Name of the migrated INI target (default: legacy)")
    migration.add_argument("--dry-run", action="store_true", help="Print the proposed YAML without writing files")
    # SUPPRESS preserves a root-level -C when the user supplies it before the subcommand.
    for item in (init, listing, version, migration):
        item.add_argument("-C", "--project", type=Path, default=argparse.SUPPRESS)
    for name in ("build", "upload", "serial", "clean", "run"):
        command = commands.add_parser(name, help="Run a configured action" if name == "run" else f"Run the target's {name} action")
        command.add_argument("-C", "--project", type=Path, default=argparse.SUPPRESS)
        command.add_argument("-t", "--target", help="Target name from ano.yaml")
        command.add_argument("-p", "--port", help="Override the target's port variable")
        command.add_argument("-b", "--baud", type=_baud, help="Override the target's baud variable")
        command.add_argument("--var", type=_variable, action="append", default=[], metavar="NAME=VALUE", help="Override a target variable (repeatable)")
        command.add_argument("--dry-run", action="store_true", help="Show commands without running tools or creating build files")
        if name == "run":
            command.add_argument("action", help="Action provided by the framework or the target's commands mapping")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "version":
            print(f"ano {__version__}")
            return 0
        if args.command == "init":
            initialize((args.project / args.directory).resolve(), args.template)
            return 0
        if args.command == "migrate":
            from ano.migration import plan_migration

            plan_migration(args.project, args.source, args.config, args.fqbn, args.target).apply(args.dry_run)
            return 0
        project = Project.load(args.project)
        if args.command == "targets":
            for target in project.targets.values():
                default = " (default)" if target.name == project.default_target else ""
                print(f"{target.name}{default}: {target.framework} — {', '.join(target.commands)}")
            return 0
        # Apply -p and -b last so they override --var regardless of argument order.
        variables = dict(args.var)
        if args.port is not None:
            variables["port"] = args.port
        if args.baud is not None:
            variables["baud"] = args.baud
        action = args.action if args.command == "run" else args.command
        return execute(project.plan(action, args.target, variables), args.dry_run)
    except (Abort, OSError) as error:
        print(f"ano: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
