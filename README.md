# motivation

I used ino extensively years ago in uni, and I was sad to see the later iteration Arturo which provides ano become discontinued. I have a lot of projects written to work in the ino/ano way, and I simply don’t like the Arduino interface very much.

I value tools that are capable of doing a lot but have a command-line first approach available to the user. 

Therefore, this repo represents a modest effort to maintain this tool/way of organizing projects, at least for my own collection of microcontroller devices. 

I am open to suggestions, but I am doing this mainly for my own amusement and for my personal legacy projects. I offer it for free as a gesture of appreciation and an attempt at paying it forward.

![Arturo Logo](docs/ArturoLogo.png)

# Arturo

The small workflow you remember from ino and ano: **init, build, upload, serial**.

Arturo keeps those commands and lets each target choose its own framework.
Describe your targets in YAML, then build with Arduino CLI, ESP-IDF, Zephyr,
CMake or Jacket for Jai. Custom commands cover other SDKs, Linux applications
and FPGA projects.

This fork is a Python 3 rewrite in development. See [current status](#current-status)
for what has been tested. The command is still `ano`.

## Install

Use Python 3.11 or newer. From a checkout of this development branch:

```sh
uv tool install .
```

For a pip and virtual environment installation, see [INSTALL](INSTALL).
Install and activate your chosen SDK separately; Arturo uses the tools and board
packages available in your environment.

## Start a project

With Arduino CLI and its AVR core installed, create an Uno project:

```sh
ano init demo
cd demo
```

Edit `src/src.ino`, then build, upload and open the serial monitor. Replace the
port below with your board's port:

```sh
ano build
ano upload -p /dev/ttyACM0
ano serial -p /dev/ttyACM0
```

For a Mega 2560, use `ano build -t mega` and `ano upload -t mega -p /dev/ttyACM0`
with the same sketch.

Choose another starter with `ano init demo --template esp-idf`:

| Template | Starting target | Tools you provide |
| --- | --- | --- |
| `arduino` (default) | Arduino Uno (default) or Mega 2560 | Arduino CLI and AVR core |
| `esp-idf` | ESP32 | Activated ESP-IDF environment |
| `zephyr` | NXP FRDM-KL25Z | Zephyr workspace and SDK; pyserial for serial |
| `cmake` | Native C application | CMake and a C compiler |
| `jacket` | Native Jai application or classic Uno firmware | Jacket and a host linker. See [Uno toolchain setup](docs/targets.md#jacket) for firmware. |

`ano init` creates native SDK source files and an `ano.yaml`. It refuses to
overwrite existing files. See [SDK setup and existing projects](docs/targets.md#sdk-setup-and-existing-projects)
when adding Arturo to an application you already have.

## Choose a target

A project can keep an ESP-IDF application in `esp32-app/` and a Zephyr application
in `zephyr-app/`. Put an `ano.yaml` alongside those directories:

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

The frameworks supply the commands:

```sh
ano targets
ano build -t esp32
ano build -t kl25z
ano upload -t esp32 -p /dev/ttyUSB0
ano build -t kl25z --dry-run
```

A single target is selected automatically. With several targets, set
`project.default_target` or pass `-t NAME`. Use `--dry-run` to inspect commands
without running tools.

The [target guide](docs/targets.md) covers variables, custom actions and SDK
setup. The [hardware examples](examples/hardware-targets/ano.yaml) also show
STM32, Orange Pi and separate DE1-SoC FPGA and ARM/HPS targets for existing native
projects. They need your board, toolchain and deployment settings.

## Bring an old project

From a project containing `ano.ini`:

```sh
ano migrate ano.ini --dry-run
ano migrate ano.ini
```

Migration creates `ano.yaml` and preserves the original configuration and source
files. It can also convert an earlier `ano.toml`. See the [migration guide](docs/migration.md)
for board selection, source layout changes and settings that need manual work.

## Current status

The command runner and migration paths are tested through the CLI. The Arduino
starter and migrated blink example compile for Uno with Arduino CLI 1.6.0 and
AVR core 1.8.8. The CMake starter builds and runs on a Linux host.
With Jacket 0.44.0, the Jai starter runs on x86-64 Linux and produces an ELF
and Intel HEX file for the ATmega328P Uno.

ESP-IDF, Zephyr and the other hardware examples have been checked for command
resolution. Device uploads, programming, deployment and serial sessions still
need hardware testing.

To work on Arturo:

```sh
scripts/run_tests.sh
python3 -m build
```

The test wrapper isolates the environment and temporary files. CMake and a C
compiler enable the native build test; Arduino CLI enables SDK argument checks.
Those checks are skipped when their tools are unavailable. Building distributions
requires the Python `build` package.

## History and license

This fork continues [Scott Dixon's Arturo](https://github.com/scottdarch/Arturo),
which continued [Amperka's ino](https://github.com/amperka/ino/commit/f23ee5cb14edc30ec087d3eab7b301736da42362).
It carries forward their small command-line workflow while adding more choices
of target and framework. Contributor history and the [MIT license](MIT-LICENSE.txt)
are preserved.
