"""Native SDK recipes used when a target omits explicit commands."""

from ano.exc import Abort


# Give each target its own sdkconfig so two chips can share an ESP-IDF source tree.
_IDF = ["idf.py", "-B", "{build_dir}", "-D", "SDKCONFIG={build_dir}/sdkconfig"]
_RECIPES = {
    "jacket": {
        "vars": {"entry": "src/main.jai"},
        # With a source file on the command line, Jacket can put the executable
        # beside the source. Give each Arturo target its own output path.
        "commands": {
            "build": [["jacket", "build", "{entry}", "-exe", "{build_dir}/app"]],
            "check": [["jacket", "check", "{entry}"]],
            "start": [["jacket", "run", "{entry}", "-exe", "{build_dir}/app"]],
        },
    },
    "arduino": {
        "vars": {"source_dir": "src", "baud": 9600},
        "commands": {
            "build": [["arduino-cli", "compile", "--fqbn", "{board}", "--build-path", "{build_dir}",
                       "--libraries", "lib", "{source_dir}"]],
            "upload": [["arduino-cli", "upload", "--fqbn", "{board}", "--input-dir", "{build_dir}",
                        "--port", "{port}", "--verify", "{source_dir}"]],
            "serial": [["arduino-cli", "monitor", "--port", "{port}", "--config", "baudrate={baud}"]],
            "boards": [["arduino-cli", "board", "listall"]],
        },
    },
    "esp-idf": {
        "vars": {"baud": 115200},
        "env": {"IDF_TARGET": "{chip}"},
        "commands": {
            "build": [[*_IDF, "build"]],
            "upload": [[*_IDF, "-p", "{port}", "flash"]],
            "serial": [[*_IDF, "-p", "{port}", "monitor", "-b", "{baud}"]],
            "clean": [[*_IDF, "clean"]],
            "configure": [[*_IDF, "menuconfig"]],
        },
    },
    "zephyr": {
        "vars": {"baud": 115200},
        "commands": {
            "build": [["west", "build", "-b", "{board}", "-d", "{build_dir}", "."]],
            "upload": [["west", "flash", "-d", "{build_dir}"]],
            "serial": [["python3", "-m", "serial.tools.miniterm", "{port}", "{baud}"]],
            "debug": [["west", "debug", "-d", "{build_dir}"]],
        },
    },
    "cmake": {
        "commands": {
            "build": [["cmake", "-S", ".", "-B", "{build_dir}"],
                      ["cmake", "--build", "{build_dir}"]],
            "check": [["ctest", "--test-dir", "{build_dir}", "--output-on-failure"]],
            "clean": [["cmake", "--build", "{build_dir}", "--target", "clean"]],
        },
    },
}


def recipe(framework):
    if framework not in _RECIPES:
        raise Abort(f"No built-in commands for framework {framework!r}; define commands explicitly or choose {', '.join(_RECIPES)}")
    return _RECIPES[framework]
