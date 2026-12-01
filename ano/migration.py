"""Convert INI Arduino projects or earlier TOML targets to YAML."""

from dataclasses import dataclass
from pathlib import Path
import re
import sys
import tomllib

from configobj import ConfigObj, ConfigObjError, Section

from ano.exc import Abort
from ano.configuration import dump_yaml
from ano.project import Project, Target


_COMMON = {"board_model", "cpu", "source_dir"}
_SUPPORTED = {
    "build": _COMMON | {"verbose"},
    "upload": _COMMON | {"serial_port"},
    "serial": {"serial_port", "baud_rate", "remainder"},
}
_MANUAL = {
    "arduino_dist", "make", "cc", "cxx", "ar", "objcopy", "memsize", "arch",
    "cppflags", "cflags", "cxxflags", "asmflags", "ldflags",
}
_COMPILABLE = {".ino", ".pde", ".c", ".cpp", ".S"}
_PRIMARY = "// Arduino CLI primary sketch. The original source files remain alongside this file.\n"


def _scalar(section, context):
    result = {}
    for key in section.scalars:
        normalized = key.replace("-", "_")
        if normalized in result:
            raise Abort(f"Ambiguous aliases in {context}: use only one spelling of {normalized}")
        result[normalized] = section[key]
    return result


def _read(paths):
    # Merge all files before applying section overrides. In legacy ano an action-specific
    # value from an earlier file can override a global value from a later one.
    combined = ConfigObj(encoding="utf-8")
    try:
        for path in paths:
            combined.merge(ConfigObj(str(path), encoding="utf-8", file_error=True))
        if unknown := set(combined.sections) - _SUPPORTED.keys():
            raise Abort(f"Cannot migrate sections: {', '.join(sorted(unknown))}; translate them manually")
        common = _scalar(combined, "global settings")
        supported_globals = set().union(*_SUPPORTED.values())
        unsupported = set(common) - supported_globals
        options = {}
        for action, allowed in _SUPPORTED.items():
            section = combined.get(action)
            if section is not None:
                if not isinstance(section, Section):
                    raise Abort(f"Expected [{action}] section, found a scalar setting named {action!r}")
                if section.sections:
                    raise Abort(f"Cannot migrate nested sections under [{action}]")
                local = _scalar(section, f"[{action}]")
                unsupported.update(f"[{action}] {key}" for key in local if key not in allowed)
            else:
                local = {}
            options[action] = common | local
        if unsupported:
            settings = ", ".join(sorted(unsupported))
            hint = "Translate these settings manually; no files were changed."
            if any(key.split()[-1] in _MANUAL for key in unsupported):
                hint = "Legacy compiler/toolchain settings need native SDK configuration; they cannot be copied to extra_flags faithfully."
            raise Abort(f"Cannot migrate settings: {settings}. {hint}")
        return options
    except (ConfigObjError, UnicodeError) as error:
        raise Abort(f"Cannot parse legacy configuration: {error}") from error


def _string(options, key, default=""):
    value = options.get(key, default)
    if not isinstance(value, str) or "\0" in value:
        raise Abort(f"Legacy {key} must be a single string, not a comma-separated list")
    return value


def _board(options, explicit):
    selections = [(_string(options[action], "board_model", "uno"),
                   _string(options[action], "cpu")) for action in ("build", "upload")]
    # The old parser used 'uno' as the CPU default and fell back to base properties.
    selections = [(board, "" if cpu == "uno" else cpu) for board, cpu in selections]
    if not explicit and selections[0] != selections[1]:
        raise Abort("Build and upload select different boards or CPUs; use --fqbn to choose their shared destination explicitly")
    model, cpu = selections[0]
    if explicit:
        fqbn = explicit
    elif ":" in model:
        fqbn = model
    elif model == "uno":
        fqbn = "arduino:avr:uno"
    else:
        raise Abort(f"Legacy board {model!r} is not globally unique; pass --fqbn PACKAGE:ARCH:BOARD from 'arduino-cli board listall'")
    parts = fqbn.split(":")
    atom = r"[A-Za-z0-9_.-]+"
    if len(parts) not in (3, 4) or any(not re.fullmatch(atom, part) for part in parts[:3]):
        raise Abort("--fqbn must be PACKAGE:ARCH:BOARD[:option=value,...]")
    board_options = {}
    if len(parts) == 4:
        for option in parts[3].split(","):
            key, equals, value = option.partition("=")
            if not equals or not re.fullmatch(atom, key) or not re.fullmatch(atom, value) or key in board_options:
                raise Abort(f"Invalid or duplicate board option in FQBN: {option!r}")
            board_options[key] = value
    if "cpu" not in board_options:
        cpus = {selection[1] for selection in selections}
        if len(cpus) > 1:
            raise Abort("Legacy CPU selections differ; include the intended cpu=VALUE option in --fqbn")
        if cpu:
            if not re.fullmatch(atom, cpu):
                raise Abort(f"Invalid legacy CPU: {cpu!r}")
            board_options["cpu"] = cpu
    suffix = ":" + ",".join(f"{key}={value}" for key, value in board_options.items()) if board_options else ""
    return ":".join(parts[:3]) + suffix


def _layout(root, options):
    source = _string(options["build"], "source_dir", "src")
    other = _string(options["upload"], "source_dir", source)
    if (root / source).resolve() != (root / other).resolve():
        raise Abort("Build and upload specify different source directories; reconcile source-dir before migrating")
    directory = (root / source).resolve()
    if not directory.is_relative_to(root) or not directory.is_dir():
        raise Abort("source-dir must be an existing directory inside this project")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}", directory.name):
        raise Abort(f"Source folder name {directory.name!r} is not a valid Arduino sketch name")
    sources = [path for path in directory.rglob("*") if path.suffix in _COMPILABLE and path.is_file()]
    if not sources:
        raise Abort(f"No Arduino source files found in {directory}")
    sketches = [path for path in sources if path.suffix in {".ino", ".pde"}]
    # Arduino CLI joins sketch files. Two files that each declare a static counter
    # can compile under old ano and fail after migration.
    if len(sketches) > 1:
        raise Abort("Multiple legacy sketches were compiled separately; Arduino CLI combines them. Consolidate them manually or convert extra sketches to .cpp before migrating")
    for path in sources:
        relative = path.relative_to(directory)
        if len(relative.parts) > 1 and (relative.parts[0] != "src" or path.suffix in {".ino", ".pde"}):
            raise Abort(f"Arduino CLI will not compile {relative}; move nested C/C++/assembly into the sketch's src subfolder and sketches into its root")
    primary = directory / f"{directory.name}.ino"
    if primary.is_symlink() and not primary.exists():
        raise Abort(f"Primary sketch path is a dangling symlink: {primary}")
    if primary.exists() and not primary.is_file():
        raise Abort(f"Primary sketch path is not a file: {primary}")
    return directory.relative_to(root).as_posix(), None if primary.exists() else primary


@dataclass(frozen=True)
class Migration:
    root: Path
    sources: tuple[Path, ...]
    content: str
    primary: Path | None = None
    library: Path | None = None

    def apply(self, dry_run=False):
        destination = self.root / "ano.yaml"
        library = self.library
        if destination.exists() or destination.is_symlink():
            raise Abort(f"Refusing to overwrite {destination}")
        if library is not None and (library.exists() or library.is_symlink()) and not library.is_dir():
            raise Abort(f"Library path is not a directory: {library}")
        if self.primary is not None and (self.primary.exists() or self.primary.is_symlink()):
            raise Abort(f"Refusing to overwrite {self.primary}")
        print("Configuration inputs (in order): " + ", ".join(map(str, self.sources)), file=sys.stderr)
        if dry_run:
            if self.primary is not None:
                print(f"Would add primary sketch: {self.primary}", file=sys.stderr)
            if library is not None and not library.exists():
                print(f"Would create library directory with README.txt: {library}", file=sys.stderr)
            print(self.content, end="")
            return
        # Record files after exclusive creation and before writing, so rollback can remove
        # a partial write without touching files that already belonged to the project.
        created = []
        new_library = False
        try:
            if library is not None and not library.exists():
                library.mkdir()
                new_library = True
                with (library / "README.txt").open("x", encoding="utf-8") as stream:
                    created.append(library / "README.txt")
                    stream.write("Place project-local Arduino library directories here.\n")
            if self.primary is not None:
                with self.primary.open("x", encoding="utf-8") as stream:
                    created.append(self.primary)
                    stream.write(_PRIMARY)
            with destination.open("x", encoding="utf-8") as stream:
                created.append(destination)
                stream.write(self.content)
        except OSError:
            for path in reversed(created):
                path.unlink()
            if new_library:
                library.rmdir()
            raise
        print(f"Created {destination}; original configuration and source files are unchanged.")
        if self.primary is not None:
            print(f"Added primary sketch: {self.primary}")


def plan_migration(root, source=None, configs=(), fqbn=None, target_name=None):
    root = Path(root).resolve()
    destination = root / "ano.yaml"
    if destination.exists() or destination.is_symlink():
        raise Abort(f"Refusing to overwrite {destination}")
    if source is None:
        # A previous migration may have left the original INI beside the newer TOML.
        source = "ano.toml" if (root / "ano.toml").exists() else "ano.ini"
    # Use the supplied filename for format detection. A symlink can point to an extensionless file.
    selected = Path(source).expanduser()
    source_path = (root / selected).resolve()
    if selected.suffix.lower() == ".toml":
        if configs or fqbn is not None or target_name is not None:
            raise Abort("--config, --fqbn and --target apply only to INI migration; TOML targets keep their settings and names")
        try:
            with source_path.open("rb") as stream:
                data = tomllib.load(stream)
        except (tomllib.TOMLDecodeError, UnicodeError) as error:
            raise Abort(f"Invalid {source_path}: {error}") from error
        Project.parse(root, data)
        content = "# Converted from TOML; the original file is unchanged.\n" + dump_yaml(data)
        return Migration(root, (source_path,), content)
    target_name = target_name or "legacy"
    paths = tuple((root / Path(path).expanduser()).resolve() for path in (*configs, source))
    options = _read(paths)
    board = _board(options, fqbn)
    source_dir, primary = _layout(root, options)
    baud = _string(options["serial"], "baud_rate", "9600")
    if not baud.isdecimal() or int(baud) <= 0:
        raise Abort("Legacy baud-rate must be a positive integer")
    remainder = options["serial"].get("remainder", [])
    if not isinstance(remainder, list) or any(not isinstance(arg, str) or "\0" in arg for arg in remainder):
        raise Abort("Legacy serial remainder must be a ConfigObj comma-separated list of arguments")
    commands = {
        "build": [["arduino-cli", "compile", "--fqbn", "{board}", "--build-path", "{build_dir}",
                   "--libraries", "{project}/lib", "{project}/{source_dir}"]],
        "upload": [["arduino-cli", "upload", "--fqbn", "{board}", "--input-dir", "{build_dir}",
                    "--port", "{port}", "--verify", "{project}/{source_dir}"]],
        # Double literal braces from the INI file so target expansion passes them through to picocom.
        "serial": [["picocom", "{port}", "-b", "{baud}", "-l",
                    *(arg.replace("{", "{{").replace("}", "}}") for arg in remainder)]],
        "boards": [["arduino-cli", "board", "listall"]],
    }
    # Legacy ano treated every nonempty INI string, including "false", as verbose.
    if _string(options["build"], "verbose"):
        commands["build"][0].append("--verbose")
    action_vars = {}
    for action in ("upload", "serial"):
        port = _string(options[action], "serial_port")
        action_vars[action] = {"port": port} if port else {}
    target = {
        "framework": "arduino",
        "vars": {"board": board, "source_dir": source_dir, "baud": int(baud)},
        "action_vars": action_vars,
        "commands": commands,
    }
    Target.parse(target_name, target)
    data = {"project": {"default_target": target_name}, "targets": {target_name: target}}
    content = "# Migrated from legacy ano configuration; original files are unchanged.\n" + dump_yaml(data)
    return Migration(root, paths, content, primary, root / "lib")
