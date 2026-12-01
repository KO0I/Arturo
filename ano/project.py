"""Load target configuration and resolve an action before running any tools."""

from dataclasses import dataclass
from pathlib import Path
import re
from string import Formatter

from ano.configuration import load_yaml
from ano.exc import Abort
from ano.frameworks import recipe


_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_RESERVED = {"project", "target", "build_dir"}
_OPTIONS = {"board", "chip", "port", "baud"}


def _table(value, context, allowed=None):
    if not isinstance(value, dict):
        raise Abort(f"{context} must be a mapping")
    if any(not isinstance(key, str) for key in value):
        raise Abort(f"Keys in {context} must be strings")
    if allowed is not None and (unknown := value.keys() - allowed):
        raise Abort(f"Unknown setting in {context}: {', '.join(sorted(unknown))}")
    return value


def _text(value, context):
    if not isinstance(value, str) or not value or "\0" in value:
        raise Abort(f"{context} must be a nonempty string without NUL characters")
    return value


def _variables(value, context):
    result = {}
    for key, item in _table(value, context).items():
        if not _VARIABLE.fullmatch(key) or key in _RESERVED:
            raise Abort(f"Invalid or reserved variable in {context}: {key}")
        # Python counts bool as an int. Reject it here so YAML "on" cannot turn into
        # the command argument "True" when the user leaves it unquoted.
        if type(item) not in (str, int) or "\0" in str(item):
            raise Abort(f"{context}.{key} must be a string or integer without NUL characters")
        result[key] = str(item)
    return result


def _expand(text, values):
    result = []
    try:
        for literal, field, specification, conversion in Formatter().parse(text):
            result.append(literal)
            if field is None:
                continue
            if not _VARIABLE.fullmatch(field) or specification or conversion:
                raise Abort(f"Invalid placeholder in {text!r}; use plain names such as {{board}}")
            if field not in values or not values[field]:
                raise Abort(f"Missing variable '{field}'; set it in target vars or pass --var {field}=VALUE")
            # Insert each value once. Braces inside a path or CLI override are literal.
            result.append(values[field])
    except ValueError as error:
        raise Abort(f"Invalid placeholder in {text!r}; escape literal braces as {{{{ and }}}}") from error
    return "".join(result)


@dataclass(frozen=True)
class Plan:
    target: str
    action: str
    directory: Path
    build_dir: Path
    commands: tuple[tuple[str, ...], ...]
    environment: dict[str, str]


@dataclass(frozen=True)
class Target:
    name: str
    framework: str
    directory: str
    variables: dict[str, str]
    action_variables: dict[str, dict[str, str]]
    environment: dict[str, str]
    commands: dict[str, tuple[tuple[str, ...], ...]]

    @classmethod
    def parse(cls, name, value):
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise Abort(f"Invalid target name {name!r}; use letters, digits, hyphens or underscores")
        context = f"targets.{name}"
        data = _table(value, context, {"framework", "directory", "vars", "action_vars", "env", "commands"} | _OPTIONS)
        framework = _text(data.get("framework", "custom"), f"{context}.framework")
        # Older TOML targets used the framework name as a label. Keep recipe
        # defaults out of targets that supply their own commands.
        defaults = {} if "commands" in data else recipe(framework)
        variables = _variables(data.get("vars", {}), f"{context}.vars")
        options = _variables({key: data[key] for key in _OPTIONS if key in data}, context)
        if duplicate := variables.keys() & options.keys():
            raise Abort(f"Define {', '.join(sorted(duplicate))} only once in {context}, directly or under vars")
        variables = _variables(defaults.get("vars", {}), context) | variables | options
        commands = {}
        for action, steps in _table(data.get("commands", defaults.get("commands")), f"{context}.commands").items():
            if not _NAME.fullmatch(action):
                raise Abort(f"Invalid action name: {action!r}")
            if not isinstance(steps, list) or not steps:
                raise Abort(f"{context}.commands.{action} must contain one or more argument arrays")
            for step in steps:
                if not isinstance(step, list) or not step or any(
                    not isinstance(arg, str) or "\0" in arg for arg in step
                ):
                    raise Abort(f"{context}.commands.{action} expects [[\"tool\", \"argument\"], ...]")
                _text(step[0], f"{context}.commands.{action} executable")
            commands[action] = tuple(tuple(step) for step in steps)
        if not commands:
            raise Abort(f"{context}.commands must define at least one action")
        action_variables = {}
        for action, values in _table(data.get("action_vars", {}), f"{context}.action_vars").items():
            if action not in commands:
                raise Abort(f"{context}.action_vars refers to an undefined action: {action}")
            action_variables[action] = _variables(values, f"{context}.action_vars.{action}")
        environment = {}
        for key, item in (defaults.get("env", {}) | _table(data.get("env", {}), f"{context}.env")).items():
            if not key or "=" in key or "\0" in key or not isinstance(item, str) or "\0" in item:
                raise Abort(f"Invalid environment setting in {context}.env: {key!r}")
            environment[key] = item
        return cls(
            name,
            framework,
            _text(data.get("directory", "."), f"{context}.directory"),
            variables,
            action_variables,
            environment,
            commands,
        )


@dataclass(frozen=True)
class Project:
    root: Path
    targets: dict[str, Target]
    default_target: str | None

    @classmethod
    def load(cls, root):
        root = Path(root).resolve()
        config = root / "ano.yaml"
        try:
            data = load_yaml(config)
        except FileNotFoundError as error:
            for legacy in ("ano.toml", "ano.ini"):
                if (root / legacy).exists():
                    raise Abort(f"This project uses {legacy}. Migrate it with 'ano migrate {legacy} --dry-run', then 'ano migrate {legacy}'.") from error
            raise Abort(f"No ano.yaml in {root}; run 'ano init' or select a project with -C PATH") from error
        return cls.parse(root, data)

    @classmethod
    def parse(cls, root, data):
        _table(data, "project configuration", {"project", "targets"})
        settings = _table(data.get("project", {}), "project", {"default_target"})
        targets = {
            name: Target.parse(name, value)
            for name, value in _table(data.get("targets"), "targets").items()
        }
        if not targets:
            raise Abort("Project configuration must define at least one target")
        default = settings.get("default_target")
        if default is not None:
            _text(default, "project.default_target")
            if default not in targets:
                raise Abort(f"Default target {default!r} is not defined")
        return cls(Path(root).resolve(), targets, default)

    def select(self, name=None):
        name = name or self.default_target
        if name is None and len(self.targets) == 1:
            name = next(iter(self.targets))
        if name not in self.targets:
            choices = ", ".join(self.targets)
            if name is None:
                raise Abort(f"Choose a target with -t NAME; available: {choices}")
            raise Abort(f"Unknown target {name!r}; available: {choices}")
        return self.targets[name]

    def plan(self, action, name=None, overrides=None):
        target = self.select(name)
        if action not in target.commands:
            available = ", ".join(target.commands)
            raise Abort(f"Target '{target.name}' has no '{action}' action; available: {available}")
        build_dir = self.root / ".build_ano" / target.name
        # Upload and serial can have different default ports. A CLI override wins for either.
        values = target.variables | target.action_variables.get(action, {})
        values |= _variables(overrides or {}, "command-line variables")
        values.update(project=str(self.root), target=target.name, build_dir=str(build_dir))
        directory = (self.root / _expand(target.directory, values)).resolve()
        # Catch missing variables in later steps before starting the first tool.
        commands = tuple(
            tuple(_expand(argument, values) for argument in command)
            for command in target.commands[action]
        )
        environment = {key: _expand(value, values) for key, value in target.environment.items()}
        return Plan(target.name, action, directory, build_dir, commands, environment)
