# Targets and toolchains

[Back to the README](../README.md)

A target is a named build or deployment configuration. It selects a framework,
working directory and variables. Firmware, Linux applications and FPGA designs
can each have their own target in the same `ano.yaml`.

## Define targets

Targets live in `ano.yaml`. An ESP32 and a KL25Z can use separate native projects
under the same directory:

```yaml
project:
  default_target: esp32

targets:
  esp32:
    framework: esp-idf
    directory: esp32-app
    chip: esp32

  kl25z:
    framework: zephyr
    directory: zephyr-app
    board: frdm_kl25z
```

## Framework defaults

Omitting `commands` selects the framework's built-in recipe:

| Framework | Required selection | Actions | Defaults |
| --- | --- | --- | --- |
| `arduino` | `board`: full Arduino FQBN | `build`, `upload`, `serial`, `boards` | Sources in `src`, local libraries in `lib`, baud 9600; upload verifies |
| `esp-idf` | `chip`: ESP-IDF chip name | `build`, `upload`, `serial`, `clean`, `configure` | `IDF_TARGET` from chip, per-target `sdkconfig`, baud 115200 |
| `zephyr` | `board`: Zephyr board name for builds | `build`, `upload`, `serial`, `debug` | Sources in the target directory, baud 115200 |
| `cmake` | None; native project supplies its settings | `build`, `check`, `clean` | Sources in the target directory |
| `jacket` | Host toolchain | `build`, `check`, `start` | Jai entry file `src/main.jai`. Set `vars.entry` for a different path. |

Set `board`, `chip`, `port` and `baud` directly on a target. Put additional
variables under `vars`, such as Arduino's `source_dir`. A setting can appear
directly or in `vars`, but cannot appear in both places. Board and port selections
are never guessed; pass missing values with `--var board=...` or `-p PORT`.

## Custom commands

For another SDK or a customized workflow, provide explicit `commands`. This
replaces the entire recipe, including its default variables and environment;
`framework` then serves as a label. This also preserves the behavior of converted
TOML projects. For example:

```yaml
targets:
  fpga:
    framework: quartus
    directory: fpga
    commands:
      build:
        - [quartus_sh, --flow, compile, "{quartus_project}"]
      program:
        - [quartus_pgm, -c, "{cable}", "{chain_file}"]
```

Invoke any named action with `ano run ACTION`. The familiar `build`, `upload`,
`serial`, and `clean` commands are shortcuts for actions with those names. An
absent action produces an error listing the available ones. Upload/build
dependencies belong to the configured tool: ESP-IDF's `flash`, for example,
may build before flashing.

Each action is a list of argument arrays, executed in order. Arguments go
directly to the executable without a shell, so spaces and shell punctuation
remain literal. For complex flows, call a script explicitly. A failed step
stops the action and its exit status is returned to the caller. Interactive
tools retain stdin/stdout/stderr.

## Variables and environment

Supported placeholders are `{project}` (absolute project path), `{target}`,
`{build_dir}` (absolute `.build_ano/TARGET`), and target variables, including
the direct settings above and entries under `vars`. Variables are strings or
integers. Use `--var NAME=VALUE` to override them; `-p PORT` and `-b BAUD` set
`port` and `baud`. These flags take precedence over a same-name `--var`.
Literal braces must be doubled as `{{` and `}}`.
Values are substituted once; there is no shell or recursive variable expansion.

The target's `directory` is relative to the project unless absolute. `env`
entries add to or override the inherited environment and accept placeholders.
All selected commands and environment values resolve before the first tool
runs. Missing required variables fail without executing any steps.

Use `action_vars` for defaults that differ between operations, such as separate
upload and monitor ports:

```yaml
targets:
  esp32:
    framework: esp-idf
    chip: esp32
    action_vars:
      upload:
        port: /dev/upload-port
      serial:
        port: /dev/monitor-port
```

Action variables override target settings; command-line variables override both.
Each action must exist in the recipe or the explicit `commands` mapping.

YAML comments and anchors are supported, including overrides of merged defaults.
Duplicate keys and unknown settings are errors. Loading uses PyYAML's safe
constructors. Quote strings that YAML could interpret as another type, such as
`"on"`, `"00123"` and `"2026-11-30"`. Every command argument must be a string;
integer variables such as `baud: 115200` are converted to strings for tools.

## Select and preview actions

Use a distinct target name for each board/configuration to keep build outputs
separate. Tools must use `{build_dir}` to receive that separation; an arbitrary
custom command can still choose its own output paths. When multiple targets
have no `default_target`, `-t` is required. A single target is selected
automatically.

Preview an action with `--dry-run`; this creates no build files and requires
neither the SDK nor the target source directory. It shows the command arguments
and working directory, not the environment overrides. A successful preview
means the configuration resolves, not that the SDK or board is compatible.
Use `-C PATH` before or after the subcommand to select a different project.

## SDK setup and existing projects

Install and activate the SDK for each target separately. Commands inherit the
current shell's environment. Arturo does not install SDKs or board packages.
The [starter configurations](../ano/templates/) are small examples to adapt.

`ano init` checks all destination files before writing and refuses conflicts.
It can create a project beside unrelated files, including a `.git` directory.
For an existing project, adapt the relevant template's `ano.yaml` to its board
and layout. Use `--dry-run` to review the generated commands before building.

### Jacket

Install Jacket and the host linker. The starter uses the same Jai source for a
native console program and classic Uno firmware. The default target runs on
your computer. See the [Jacket installation guide](https://jacket.matteopolak.com/learn/getting-started).

```sh
ano init hello --template jacket
cd hello
ano run check
ano run start
```

For the Uno, Jacket's `Arduino_Uno` board module supplies the startup code,
ATmega328P memory layout and 9600-baud serial console. The firmware build
requires a Jacket installation with the AVR backend, `ld.lld`, AVR compiler
builtins and `avr-objcopy` on your PATH. Use `jacket toolchain check Arduino_Uno`
to inspect your setup. QEMU is optional for compiling. Jacket lists bare-metal
support as experimental. See the [toolchain guide](https://jacket.matteopolak.com/guides/toolchains).

```sh
ano build -t uno
```

The outputs are `.build_ano/uno/app.elf` and `.build_ano/uno/app.hex`. With
Arduino CLI and its AVR core installed, `ano upload -t uno -p PORT` selects
the HEX file and `ano serial -t uno -p PORT` opens the monitor. The build was
verified with Jacket 0.44.0 on Linux. Upload and serial still need a board test.
The Mega 2560 uses a different MCU and memory layout. Its existing Arturo
target uses the Arduino starter.

If LLD reports an unknown relocation in a debug section of `libgcc.a`, these
commands worked with Arduino's AVR GCC 7.3.0. Run them from the project with
that toolchain's `bin` directory on your PATH. They strip debug information
from a local copy of the ATmega328P runtime and select it for this build.

```sh
mkdir -p .build_ano/uno
avr-objcopy --strip-debug "$(avr-gcc -mmcu=atmega328p -print-libgcc-file-name)" .build_ano/uno/libgcc.a
JAIC_COMPILER_RT="$PWD/.build_ano/uno/libgcc.a" ano build -t uno
```

### Arduino

The recipe expects a sketch under `src` and a local library directory named
`lib`, both relative to the target's `directory`. Change `vars.source_dir` for
a sketch stored elsewhere. For example, a project with `blink/blink.ino` can use:

```yaml
targets:
  uno:
    framework: arduino
    board: arduino:avr:uno
    vars:
      source_dir: blink
```

Create `lib` in the target directory if it is missing; in this example, that is
alongside `ano.yaml`. The sketch folder must have a matching primary `.ino`
filename, as in `blink/blink.ino`. Set `board` to the
full identifier from your installed core; `ano run boards` lists identifiers.
For an old ino/ano project, use the [migration guide](migration.md).

### ESP-IDF

Set `chip` to the application's actual chip, such as `esp32` or `esp32s3`.
The recipe passes this setting to ESP-IDF through `IDF_TARGET`.

The ESP-IDF recipe puts `sdkconfig` in each target's build folder.
When adopting an existing ESP-IDF application, preserve its configuration before
the first build: copy its `sdkconfig` to `.build_ano/esp32/sdkconfig` (create the
directory first, and use your actual target name). In the hardware example,
the source is `esp32/sdkconfig` and the destination is relative to the outer
Arturo project. Otherwise ESP-IDF will generate fresh defaults. Alternatively,
define explicit `commands` without the `-D`, `SDKCONFIG=...` argument pair to
keep using its original configuration location; that location will then be
shared by any targets pointing to the same SDK project. Explicit commands replace
the entire recipe, so include each action, variable and environment setting you
need, including `IDF_TARGET` when appropriate.

### Zephyr

Create the project inside an initialized west workspace, or set up Zephyr's
out-of-tree application environment. The serial action requires `python3` to
resolve to an interpreter with pyserial. Supply the intended port with `-p PORT`
or a target setting.

## Hardware examples

[The hardware configuration](../examples/hardware-targets/ano.yaml) defines
targets for existing native projects. Supply those projects in the named source
directories and replace the example paths and uppercase values below with your
settings. Target names come from `ano.yaml`; the SDK supplies its board catalog.

```sh
ano build -t esp32
ano build -t kl25z
ano build -t stm32 --var board=YOUR_ZEPHYR_BOARD
```

Build the Linux application with a toolchain matching its CPU, OS and sysroot,
then deploy the executable. The examples assume the executable is named `hello`;
edit the deploy action if yours has another name. Deployment requires `scp` and
SSH access to the destination:

```sh
ano build -t orange_pi --var toolchain=/absolute/path/orange-pi.cmake
ano run deploy -t orange_pi --var destination=user@host:/path/to/hello
ano build -t de1_hps --var toolchain=/absolute/path/de1-hps.cmake
ano run deploy -t de1_hps --var destination=user@host:/path/to/hello
```

For the FPGA, use a native Quartus project with the board's pin assignments and
a reviewed programmer chain file:

```sh
ano build -t de1_fpga --var quartus_project=YOUR_QUARTUS_PROJECT
ano run program -t de1_fpga --var cable=YOUR_CABLE --var chain_file=reviewed.cdf
```

| Hardware | Configuration approach | Project-specific information still needed |
| --- | --- | --- |
| Uno and Mega 2560 | Arduino CLI with the AVR core, using the same sketch in `arduino-app/src` | Create `arduino-app/lib` for local libraries and select the upload port |
| ESP32 | [ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/tools/idf-py.html), or an [Arduino ESP32 core](https://docs.espressif.com/projects/arduino-esp32/en/latest/installing.html) | Exact ESP32 variant and serial port |
| NXP FRDM-KL25Z | [Zephyr's `frdm_kl25z` target](https://docs.zephyrproject.org/latest/boards/nxp/frdm_kl25z/doc/index.html) | SDK and debug-probe setup |
| STM32 | [Zephyr board selection](https://docs.zephyrproject.org/latest/develop/west/build-flash-debug.html), or commands for an existing STM32Cube/CMake project | Exact board, framework and probe |
| Orange Pi | CMake Linux application build and an explicit deployment action | Exact model, OS, matching compiler/sysroot and destination |
| DE1-SoC FPGA | Quartus compilation and a reviewed programmer chain file | Existing project, pin constraints and intended JTAG cable |
| DE1-SoC ARM/HPS | Separate Linux application build and deployment | HPS OS/sysroot, compiler and destination |

The [DE1-SoC combines a Cyclone V FPGA and an ARM Cortex-A9 HPS](https://www.terasic.com.tw/cgi-bin/page/archive.pl?CategoryNo=205&Language=English).
Its FPGA and HPS use separate targets. Quartus must be a version/edition that
supports Cyclone V; the example uses the documented
[`quartus_sh --flow compile`](https://cdrdv2-public.intel.com/653795/quartusii_handbook_archive_130.pdf)
and [`quartus_pgm` chain-file interface](https://cdrdv2-public.intel.com/654662/tclscriptrefmnl.pdf).
Linux deployment here means copying an application, not installing an OS image
or managing a remote service. Quartus retains the output-directory settings
of its native project.
