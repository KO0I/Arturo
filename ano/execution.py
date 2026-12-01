"""Run a resolved SDK action with its terminal streams and exit status intact."""

import os
import shlex
import subprocess
import sys

from ano.exc import Abort
from ano.project import Plan


def execute(plan: Plan, dry_run: bool = False) -> int:
    print(f"[{plan.target}] {plan.action} in {plan.directory}", flush=True)
    if dry_run:
        for command in plan.commands:
            print(shlex.join(command))
        return 0
    if not plan.directory.is_dir():
        raise Abort(f"Target directory does not exist: {plan.directory}")
    if plan.action == "build":
        plan.build_dir.mkdir(parents=True, exist_ok=True)
    environment = os.environ | plan.environment
    for command in plan.commands:
        print(shlex.join(command), flush=True)
        try:
            # Keep the argument list intact. shlex.join above only formats the terminal output.
            result = subprocess.run(command, cwd=plan.directory, env=environment, check=False)
        except FileNotFoundError:
            print(f"ano: tool not found: {command[0]}; install or activate the target's SDK", file=sys.stderr)
            return 127
        except PermissionError:
            print(f"ano: cannot execute: {command[0]}", file=sys.stderr)
            return 126
        if result.returncode:
            # subprocess reports a POSIX signal as -N. Shell callers expect 128 + N.
            return result.returncode if result.returncode > 0 else 128 - result.returncode
    return 0
