# Migrate an existing project

[Back to the README](../README.md)

`ano migrate` converts configuration to `ano.yaml`. Preview the conversion with
`--dry-run`, then repeat the command without it to write the files. Existing
configuration and source files are preserved.

Without a source argument, migration selects `ano.toml` when present, otherwise
`ano.ini`. The examples below name the input explicitly. Migration refuses to
overwrite an existing `ano.yaml`.

## From ano.ini

This development version replaces the Python 2 AVR build engine. The original
implementation and history remain on `master` and in the upstream repository.
Run the migration in an existing project, or supply its directory with `-C`:

```sh
ano migrate ano.ini --dry-run
ano migrate ano.ini
ano build
```

The preview prints valid proposed YAML to stdout and planned filesystem additions
to stderr. INI migration creates `ano.yaml` with a `legacy` target; use `-t NAME` to
choose another target name. It preserves `ano.ini` and all existing source files,
refuses to overwrite an existing `ano.yaml`, and creates `lib/README.txt` when
the library directory is missing.

### Source layout

When Arduino CLI needs a folder-matching primary sketch, migration adds an empty
one, such as `src/src.ino`, leaving `src/sketch.ino` intact. Unsupported nested
source layouts stop migration so Arduino CLI cannot silently skip those files.
Projects with multiple `.ino`/`.pde` files also require manual consolidation or
conversion to `.cpp`: the old builder compiled them separately, while Arduino
CLI combines sketches and can change macro or static-symbol behavior.
See the [Arduino sketch layout](https://arduino.github.io/arduino-cli/1.6/sketch-specification/)
and the [migrated blink example](../examples/legacy-blink/ano.yaml).

### Board selection

For boards other than Uno, use the full identifier from your installed core:

```sh
ano migrate ano.ini --fqbn arduino:avr:nano --dry-run
ano migrate ano.ini --fqbn arduino:avr:nano
```

An explicit legacy `cpu` becomes a `cpu=...` FQBN option unless the supplied
FQBN already selects a CPU. Without a legacy CPU setting, no CPU option is
invented. Short legacy board names are not globally unique: only the original
Uno default is inferred. Conflicting build/upload boards require an explicit
FQBN, and conflicting CPUs require a CPU option in that FQBN. Install the
matching Arduino CLI core separately; migration does not install tools.

### Shared configuration

For INI migration, only the project's `ano.ini` is read by default. To preserve
settings from shared configuration, select those files explicitly in their
original order:

```sh
ano migrate ano.ini --config /etc/ano.ini --config ~/.anorc --dry-run
```

The project file is merged last, and command sections then override global
settings, as in the original implementation. A positional source filename can
replace `ano.ini`. ConfigObj reads quoting, comma lists and its interpolation
syntax. Original comments remain in the INI file; generated YAML contains the
converted settings. Ambiguous hyphen/underscore aliases are rejected.

### Settings and compatibility

Migration carries over board/CPU selection, source directory, separate upload
and serial ports, monitor baud and verbose build settings. Upload commands
request `--verify`, preserving the old avrdude verification step. The
migrated serial action retains `picocom` and its extra argument list; install
picocom separately or edit that action to use a different monitor. Missing
ports require `-p PORT` at runtime. Original nonempty `verbose` strings were
truthy even when spelled `false`; migration preserves that behavior. Review
that setting if it differs from what you intended.

Explicit compiler flags, tool overrides, `arduino-dist`, `quiet`, unknown options
and unsupported sections stop migration with their names, before any files are
written. Arduino CLI upload has no equivalent `--quiet` flag. These settings
need deliberate translation to the native SDK; copying them into generic extra
flags would change their meaning. A rejected
migration leaves the original project intact.

The historical compiler flags, `preproc`, and `list-models` interfaces are not
compatibility aliases. Use the native tools or configured actions; Arduino
projects include `ano run boards`.

## From ano.toml

For projects created during the initial overhaul:

```sh
ano migrate ano.toml --dry-run
ano migrate ano.toml
```

This converts the configuration to `ano.yaml`, preserving target names, variables,
environment settings and explicit argument arrays. It leaves the TOML file intact
and adds no sketch files or library directories. INI-only options (`--config`,
`--fqbn`, `--target`) are rejected for TOML conversion. Unsupported values fail
before files are written.

Once YAML exists, normal commands use it. Python's packaging file,
`pyproject.toml`, is separate from target configuration and remains TOML.
