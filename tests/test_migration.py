import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import yaml
import unittest

from ano.project import Project


ROOT = Path(__file__).resolve().parents[1]


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ano migration ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "src" / "sketch.ino"
        self.source.parent.mkdir()
        self.source.write_text("void setup() {}\nvoid loop() {}\n")
        self.ini = self.root / "ano.ini"
        self.ini.write_text("board-model = uno\n")
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(self.root),
            "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8", "TZ": "UTC",
        }

    def cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-m", "ano", *args], cwd=self.root, env=self.env,
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file()}

    def test_preview_is_valid_yaml_and_conversion_preserves_original_files(self):
        self.ini.write_text('board-model = uno\nserial-port = "/dev/a port" # comment\n[serial]\nbaud-rate = 115200\n')
        before = self.snapshot()
        preview = self.cli("migrate", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / "lib").exists())
        parsed = yaml.safe_load(preview.stdout)
        self.assertEqual(parsed["targets"]["legacy"]["vars"]["board"], "arduino:avr:uno")
        self.assertIn("Would add primary sketch", preview.stderr)
        self.cli("migrate")
        self.assertEqual((self.root / "ano.yaml").read_text(), preview.stdout)
        for name, contents in before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)
        self.assertTrue((self.root / "src/src.ino").is_file())
        self.assertTrue((self.root / "lib").is_dir())
        self.assertTrue((self.root / "lib/README.txt").is_file())
        self.cli("build", "--dry-run")
        self.cli("upload", "--dry-run")
        self.cli("serial", "--dry-run")
        after = self.snapshot()
        repeat = self.cli("migrate", code=2)
        self.assertIn("Refusing to overwrite", repeat.stderr)
        self.assertEqual(self.snapshot(), after)

    def test_global_and_section_precedence_across_explicit_files(self):
        system = self.root / "system.ini"
        system.write_text('serial-port = /dev/system\n[upload]\nserial-port = /dev/probe\n')
        user = self.root / "user.ini"
        user.write_text('serial-port = /dev/user\n[serial]\nbaud-rate = 57600\n')
        self.ini.write_text('board-model = uno\nserial-port = /dev/local\n')
        self.cli("migrate", "--config", str(system), "--config", str(user))
        project = Project.load(self.root)
        self.assertIn("/dev/probe", project.plan("upload").commands[0])
        self.assertIn("/dev/local", project.plan("serial").commands[0])
        self.assertIn("57600", project.plan("serial").commands[0])
        for action in ("upload", "serial"):
            self.assertIn("OVERRIDE", project.plan(action, overrides={"port": "OVERRIDE"}).commands[0])

    def test_section_defaults_and_cli_overrides_reach_real_child_processes(self):
        self.ini.write_text('serial-port = /dev/default\n[upload]\nserial-port = /dev/uploader\n[serial]\nserial-port = /dev/monitor\n')
        self.cli("migrate")
        tools = self.root / "tools"
        tools.mkdir()
        for name in ("arduino-cli", "picocom"):
            executable = tools / name
            executable.write_text(
                f"#!{sys.executable}\nimport json, pathlib, sys\n"
                f"pathlib.Path({str(self.root / (name + '.json'))!r}).write_text(json.dumps(sys.argv[1:]))\n"
            )
            executable.chmod(0o755)
        self.env["PATH"] = str(tools) + os.pathsep + self.env["PATH"]
        for action, tool, default in (("upload", "arduino-cli", "/dev/uploader"), ("serial", "picocom", "/dev/monitor")):
            self.cli(action)
            self.assertIn(default, json.loads((self.root / (tool + ".json")).read_text()))
            self.cli(action, "--var", "port=lower-priority", "-p", "explicit port")
            self.assertIn("explicit port", json.loads((self.root / (tool + ".json")).read_text()))

    def test_quoted_interpolated_values_and_picocom_arguments_are_preserved(self):
        self.ini.write_text(
            'board_model = uno\nserial_port = "/dev/quoted,# port"\n'
            '[serial]\nserial-port = "%(serial_port)s"\n'
            'remainder = "--imap=lfcrlf", "literal,{brace}", "-x", ""\n'
        )
        self.cli("migrate")
        command = Project.load(self.root).plan("serial").commands[0]
        self.assertEqual(command, ("picocom", "/dev/quoted,# port", "-b", "9600", "-l", "--imap=lfcrlf", "literal,{brace}", "-x", ""))

    def test_non_uno_board_requires_explicit_fqbn_and_cpu_is_carried_over(self):
        self.ini.write_text('board-model = nano\ncpu = atmega328old\n')
        result = self.cli("migrate", code=2)
        self.assertIn("--fqbn", result.stderr)
        self.assertFalse((self.root / "ano.yaml").exists())
        self.cli("migrate", "--fqbn", "arduino:avr:nano", "-t", "nano")
        self.assertIn("arduino:avr:nano:cpu=atmega328old", Project.load(self.root).plan("build").commands[0])

    def test_different_legacy_boards_require_explicit_destination(self):
        self.ini.write_text('[build]\nboard-model = uno\n[upload]\nboard-model = nano\n')
        self.cli("migrate", code=2)
        self.cli("migrate", "--fqbn", "arduino:avr:uno")
        project = Project.load(self.root)
        for action in ("build", "upload"):
            self.assertIn("arduino:avr:uno", project.plan(action, overrides={"port": "test"}).commands[0])

    def test_different_legacy_cpus_need_an_explicit_cpu_option(self):
        self.ini.write_text('board-model = nano\n[build]\ncpu = atmega328\n[upload]\ncpu = atmega328old\n')
        self.cli("migrate", "--fqbn", "arduino:avr:nano", code=2)
        self.cli("migrate", "--fqbn", "arduino:avr:nano:cpu=atmega328")
        self.assertIn("arduino:avr:nano:cpu=atmega328", Project.load(self.root).plan("build").commands[0])

    def test_missing_ports_require_a_runtime_selection(self):
        self.cli("migrate")
        for action in ("serial", "upload"):
            self.cli(action, "--dry-run", code=2)
            self.cli(action, "--dry-run", "-p", "explicit-port")

    def test_custom_source_directory_and_existing_primary_are_preserved(self):
        self.source.parent.rename(self.root / "firmware")
        primary = self.root / "firmware/firmware.ino"
        (self.root / "firmware/sketch.ino").rename(primary)
        self.ini.write_text('board-model = uno\nsource-dir = firmware\n')
        before = self.snapshot()
        self.cli("migrate")
        for name, contents in before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)
        self.assertIn(str(self.root / "firmware"), Project.load(self.root).plan("build").commands[0])

    def test_unsupported_settings_fail_without_partial_migration(self):
        cases = [
            "[build]\ncppflags = -DCUSTOM=1\n",
            "arduino-dist = /some/old/ide\n",
            "[build]\ncc = custom-compiler\n",
            "[serial]\nbaud-rate = nope\n",
            "[serial]\nremainder = not-a-list\n",
            "board-model = uno\nboard_model = nano\n",
            "[build]\n[[nested]]\nvalue = something\n",
            "[unknown]\nsetting = value\n",
            "source-dir = %(missing)s\n",
            "board-model = uno\nboard-model = nano\n",
            "[build]\nsource-dir = src\n[upload]\nsource-dir = other\n",
            "[upload]\nquiet = false\n",
            "build = unexpected-scalar\n",
        ]
        for config in cases:
            with self.subTest(config=config):
                self.ini.write_text(config)
                before = self.snapshot()
                self.cli("migrate", code=2)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.root / "lib").exists())

    def test_missing_explicit_config_is_not_silently_ignored(self):
        self.cli("migrate", "--config", "missing.ini", code=2)
        self.assertFalse((self.root / "ano.yaml").exists())

    def test_no_personal_configuration_is_read_without_explicit_selection(self):
        (self.root / ".anorc").write_text("board-model = different-board\n")
        self.cli("migrate")
        self.assertIn("arduino:avr:uno", Project.load(self.root).plan("build").commands[0])

    def test_nested_sources_that_arduino_would_skip_are_rejected(self):
        nested = self.root / "src/nested"
        nested.mkdir()
        (nested / "helper.cpp").write_text("int helper() { return 42; }\n")
        self.cli("migrate", code=2)
        self.assertFalse((self.root / "ano.yaml").exists())
        nested.rename(self.root / "src/src")
        self.cli("migrate")

    def test_library_conflict_prevents_primary_sketch_creation(self):
        (self.root / "lib").write_text("user data")
        before = self.snapshot()
        self.cli("migrate", code=2)
        self.assertEqual(self.snapshot(), before)

    def test_legacy_string_boolean_behavior_is_preserved(self):
        self.ini.write_text('[build]\nverbose = false\n')
        self.cli("migrate")
        project = Project.load(self.root)
        self.assertIn("--verbose", project.plan("build").commands[0])

    def test_multiple_sketch_translation_units_require_manual_conversion(self):
        self.source.write_text("static int counter;\nvoid setup() {}\nvoid loop() {}\n")
        (self.root / "src/other.ino").write_text("static int counter;\n")
        before = self.snapshot()
        result = self.cli("migrate", code=2)
        self.assertIn("compiled separately", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_toml_conversion_preserves_targets_and_runs_the_same_explicit_commands(self):
        folder = self.root / "app with spaces"
        folder.mkdir()
        recorder = "import json, os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(args=sys.argv[2:], flavor=os.environ['TEST_FLAVOR'], cwd=os.getcwd())))"
        command = [sys.executable, "-c", recorder, "{build_dir}/receipt.json", "{board}", "{literal}", "{{brace}}"]
        source = self.root / "ano.toml"
        source.write_text(
            '[project]\ndefault_target = "on"\n'
            '[targets.on]\nframework = "esp-idf"\ndirectory = "app with spaces"\n'
            '[targets.on.vars]\nboard = "00123"\nliteral = "no"\n'
            '[targets.on.env]\nTEST_FLAVOR = "{board}"\n'
            '[targets.on.action_vars.upload]\nport = "COM 1"\n'
            '[targets.on.commands]\n'
            f'build = {json.dumps([command])}\n'
            'upload = [["programmer", "{port}", "--verify"]]\n'
            '[targets.other.commands]\nprogram = [["quartus_pgm", "-c", "{cable}", "{chain_file}"]]\n'
        )
        before = self.snapshot()
        preview = self.cli("migrate", "--dry-run")
        self.assertEqual(yaml.safe_load(preview.stdout), tomllib.loads(source.read_text()))
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("Would add primary sketch", preview.stderr)
        self.cli("migrate")
        self.assertEqual((self.root / "ano.yaml").read_text(), preview.stdout)
        for name, contents in before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)
        self.assertFalse((self.root / "lib").exists())
        self.assertFalse((self.root / "src/src.ino").exists())
        self.cli("build")
        receipt = json.loads((self.root / ".build_ano/on/receipt.json").read_text())
        self.assertEqual(receipt, {"args": ["00123", "no", "{brace}"], "flavor": "00123", "cwd": str(folder)})
        project = Project.load(self.root)
        self.assertEqual(project.plan("upload").commands, (("programmer", "COM 1", "--verify"),))
        self.assertEqual(project.plan("program", "other", {"cable": "USB 0", "chain_file": "board.cdf"}).commands,
                         (("quartus_pgm", "-c", "USB 0", "board.cdf"),))

    def test_toml_conversion_rejects_ini_only_options_without_writes(self):
        (self.root / "ano.toml").write_text('[targets.host.commands]\nbuild = [["tool"]]\n')
        for args in (("--config", "ano.ini"), ("--fqbn", "arduino:avr:uno"), ("-t", "renamed")):
            with self.subTest(args=args):
                before = self.snapshot()
                result = self.cli("migrate", "ano.toml", *args, code=2)
                self.assertIn("apply only to INI", result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_invalid_toml_is_not_converted(self):
        for content in ('targets = [', '[targets.demo]\ncommands = "bad"', '[targets.demo.vars]\nnumber = 1.5\n[targets.demo.commands]\nbuild = [["tool"]]'):
            with self.subTest(content=content):
                (self.root / "ano.toml").write_text(content)
                before = self.snapshot()
                self.cli("migrate", code=2)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.root / "lib").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_toml_symlink_uses_the_selected_filename_to_choose_its_format(self):
        source = self.root / "stored config"
        source.write_text('[targets.host.commands]\nbuild = [["tool"]]\n')
        (self.root / "ano.toml").symlink_to(source)
        self.cli("migrate")
        self.assertEqual(Project.load(self.root).plan("build").commands, (("tool",),))
        self.assertTrue((self.root / "ano.toml").is_symlink())
        self.assertFalse((self.root / "lib").exists())

    def test_explicit_ini_source_overrides_toml_auto_selection(self):
        (self.root / "ano.toml").write_text("invalid older target file")
        self.cli("migrate", "ano.ini")
        self.assertIn("arduino:avr:uno", Project.load(self.root).plan("build").commands[0])

    def test_existing_yaml_is_never_overwritten_by_either_migration(self):
        (self.root / "ano.yaml").write_text("user configuration")
        (self.root / "ano.toml").write_text('[targets.host.commands]\nbuild = [["tool"]]\n')
        before = self.snapshot()
        for source in ("ano.ini", "ano.toml"):
            result = self.cli("migrate", source, code=2)
            self.assertIn("Refusing to overwrite", result.stderr)
            self.assertEqual(self.snapshot(), before)

    @unittest.skipUnless(shutil.which("arduino-cli"), "Arduino CLI is required for SDK argument validation")
    def test_migrated_sdk_commands_use_accepted_flags_and_request_verification(self):
        self.cli("migrate")
        project = Project.load(self.root)
        for action in ("build", "upload"):
            command = project.plan(action, overrides={"port": "TEST_PORT"}).commands[0]
            if action == "upload":
                self.assertIn("--verify", command)
            result = subprocess.run([*command, "--help"], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
