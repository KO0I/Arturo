import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

from ano.configuration import dump_yaml
from ano.project import Project

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "ano" / "templates"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="arturo test ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.project = self.root / "project with spaces"
        self.project.mkdir()
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.root),
            "PYTHONPATH": str(ROOT),
            "LANG": "C.UTF-8",
            "TZ": "UTC",
        }
        self.recorder = self.root / "record.py"
        self.recorder.write_text(
            "import json, os, pathlib, sys\n"
            "path = pathlib.Path(sys.argv[1])\n"
            "path.parent.mkdir(parents=True, exist_ok=True)\n"
            "path.write_text(json.dumps({'args': sys.argv[2:], 'cwd': os.getcwd(), "
            "'flavor': os.environ.get('TEST_FLAVOR')}))\n"
        )

    def cli(self, *args, cwd=None, code=0):
        result = subprocess.run(
            [sys.executable, "-m", "ano", *map(str, args)],
            cwd=cwd or self.project, env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def write(self, text):
        (self.project / "ano.yaml").write_text(text if isinstance(text, str) else dump_yaml(text))

    def record_command(self, destination, *args):
        return [sys.executable, str(self.recorder), str(destination), *args]

    def configure(self, commands, target="demo", extra=None):
        self.write({"targets": {target: {"commands": commands} | (extra or {})}})

    def test_target_selection_changes_tools_context_and_keeps_outputs_separate(self):
        (self.project / "firmware").mkdir()
        targets = {}
        for name, framework in (("esp32", "esp-idf"), ("kl25z", "zephyr")):
            output = "{build_dir}/receipt.json"
            command = self.record_command(output, "{board}", "{target}")
            targets[name] = {
                "framework": framework, "directory": "firmware", "board": f"{name}-board",
                "env": {"TEST_FLAVOR": "{target}"}, "commands": {"build": [command]},
            }
        self.write({"targets": targets})
        self.cli("build", code=2)
        self.assertFalse((self.project / ".build_ano").exists())
        for name in ("esp32", "kl25z"):
            self.cli("build", "-t", name)
            receipt = json.loads((self.project / ".build_ano" / name / "receipt.json").read_text())
            self.assertEqual(receipt["args"], [f"{name}-board", name])
            self.assertEqual(receipt["flavor"], name)
            self.assertEqual(receipt["cwd"], str(self.project / "firmware"))

    def test_default_target_and_project_flag_work_before_or_after_command(self):
        self.configure({"build": [self.record_command("{build_dir}/receipt.json")]})
        config = yaml.safe_load((self.project / "ano.yaml").read_text())
        self.write(config | {"project": {"default_target": "demo"}})
        self.cli("-C", self.project, "build", cwd=self.root)
        self.cli("build", "-C", self.project, cwd=self.root)
        self.assertTrue((self.project / ".build_ano/demo/receipt.json").exists())

    def test_arguments_are_literal_and_cli_variables_override_project_defaults(self):
        payload = "a; touch PWNED; $(touch ALSO_PWNED) `touch THIRD`"
        self.configure(
            {"serial": [self.record_command("{project}/receipt.json", "{port}", "{baud}", "{board}", "{{literal}}", "")]},
            extra={"port": "old", "baud": 9600, "board": "old-board"},
        )
        self.cli("serial", "-p", payload, "-b", "115200", "--var", "board=new=board")
        receipt = json.loads((self.project / "receipt.json").read_text())
        self.assertEqual(receipt["args"], [payload, "115200", "new=board", "{literal}", ""])
        for name in ("PWNED", "ALSO_PWNED", "THIRD"):
            self.assertFalse((self.project / name).exists())

    def test_failed_step_stops_sequence_and_preserves_exit_status(self):
        self.configure({"build": [
            [sys.executable, "-c", "import sys; sys.exit(23)"],
            self.record_command("{project}/should-not-exist.json"),
        ]})
        self.cli("build", code=23)
        self.assertFalse((self.project / "should-not-exist.json").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX signal exit status")
    def test_tool_signal_exit_status_is_preserved(self):
        self.configure({"build": [[sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"]]})
        self.cli("build", code=143)

    def test_all_steps_are_resolved_before_any_tool_runs(self):
        self.configure({"build": [
            self.record_command("{project}/should-not-exist.json"),
            ["tool", "{missing}"],
        ]})
        result = self.cli("build", code=2)
        self.assertIn("Missing variable 'missing'", result.stderr)
        self.assertFalse((self.project / "should-not-exist.json").exists())
        self.assertFalse((self.project / ".build_ano").exists())

    def test_missing_tools_report_actionable_error_and_dry_run_has_no_writes(self):
        self.configure({"build": [["missing-arturo-sdk-xyz", "{build_dir}"]]})
        before = set(self.project.rglob("*"))
        result = self.cli("build", "--dry-run")
        self.assertIn("missing-arturo-sdk-xyz", result.stdout)
        self.assertEqual(set(self.project.rglob("*")), before)
        result = self.cli("build", code=127)
        self.assertIn("install or activate", result.stderr)

    def test_unsupported_actions_and_unknown_targets_do_not_run_tools(self):
        self.configure({"build": [self.record_command("{project}/receipt.json")]})
        result = self.cli("upload", code=2)
        self.assertIn("has no 'upload' action", result.stderr)
        self.cli("build", "-t", "unknown", code=2)
        self.assertFalse((self.project / "receipt.json").exists())
        self.assertFalse((self.project / ".build_ano").exists())

    def test_custom_action_executes_without_firmware_or_serial_assumptions(self):
        self.configure({"program": [self.record_command("{project}/programmed.json", "{chain}")]})
        self.cli("run", "program", "--var", "chain=reviewed chain.cdf")
        self.assertEqual(json.loads((self.project / "programmed.json").read_text())["args"], ["reviewed chain.cdf"])

    def test_framework_defaults_reach_tools_with_selected_chip_board_and_directory(self):
        tools = self.root / "tools"
        tools.mkdir()
        receipt = self.root / "sdk.json"
        for name in ("idf.py", "west"):
            executable = tools / name
            executable.write_text(
                f"#!{sys.executable}\nimport json, os, pathlib, sys\n"
                f"pathlib.Path({str(receipt)!r}).write_text(json.dumps("
                "{'args': sys.argv[1:], 'chip': os.environ.get('IDF_TARGET'), 'cwd': os.getcwd()}))\n"
            )
            executable.chmod(0o755)
        self.env["PATH"] = str(tools) + os.pathsep + self.env["PATH"]
        (self.project / "esp app").mkdir()
        (self.project / "zephyr app").mkdir()
        self.write("""
targets:
  esp:
    framework: esp-idf
    chip: esp32
    directory: esp app
    action_vars:
      upload: {port: saved-port}
  kl25:
    framework: zephyr
    board: frdm_kl25z
    directory: zephyr app
""")
        self.cli("build", "-t", "esp", "--var", "chip=esp32s3")
        result = json.loads(receipt.read_text())
        self.assertEqual(result["chip"], "esp32s3")
        self.assertEqual(result["cwd"], str(self.project / "esp app"))
        self.assertEqual(result["args"], ["-B", str(self.project / ".build_ano/esp"),
                         "-D", f"SDKCONFIG={self.project}/.build_ano/esp/sdkconfig", "build"])
        self.cli("upload", "-t", "esp")
        self.assertEqual(json.loads(receipt.read_text())["args"][-3:], ["-p", "saved-port", "flash"])
        self.cli("upload", "-t", "esp", "-p", "runtime-port")
        self.assertEqual(json.loads(receipt.read_text())["args"][-3:], ["-p", "runtime-port", "flash"])
        self.cli("build", "-t", "kl25")
        result = json.loads(receipt.read_text())
        self.assertIsNone(result["chip"])
        self.assertEqual(result["cwd"], str(self.project / "zephyr app"))
        self.assertEqual(result["args"], ["build", "-b", "frdm_kl25z", "-d", str(self.project / ".build_ano/kl25"), "."])

    def test_explicit_commands_replace_framework_defaults_completely(self):
        self.configure({"build": [self.record_command("{build_dir}/receipt.json")]}, extra={"framework": "esp-idf"})
        # No chip is needed, because explicit commands do not inject IDF_TARGET.
        self.cli("build")
        self.assertTrue((self.project / ".build_ano/demo/receipt.json").exists())
        self.cli("upload", code=2)

    def test_recipe_never_guesses_an_unspecified_board(self):
        self.write("targets: {device: {framework: arduino}}")
        result = self.cli("build", "--dry-run", code=2)
        self.assertIn("Missing variable 'board'", result.stderr)
        self.cli("build", "--dry-run", "--var", "board=arduino:avr:uno")
        self.assertFalse((self.project / ".build_ano").exists())

    def test_missing_target_directory_is_reported_before_build_writes(self):
        self.configure({"build": [[sys.executable, "--version"]]}, extra={"directory": "missing"})
        self.cli("build", code=2)
        self.assertFalse((self.project / ".build_ano").exists())

    def test_invalid_configuration_is_reported_without_running_tools(self):
        cases = [
            "targets: [",
            "", "[]", "targets: null", "targets: {}",
            "targets: {demo: {commands: command}}",
            "targets: {demo: {commands: {build: shell command}}}",
            "targets: {demo: {commands: {build: [[tool, 42]]}}}",
            "targets: {demo: {commands: {build: []}}}",
            "targets: {demo: {framwork: typo, commands: {build: [[tool]]}}}",
            "targets: {'../outside': {commands: {build: [[tool]]}}}",
            "project: {default_target: [demo]}\ntargets: {demo: {framework: cmake}}",
            "targets: {demo: {vars: {build_dir: /outside}, commands: {build: [[tool]]}}}",
            "targets: {demo: {commands: {build: [[tool, '{target.__class__}']]}}}",
            "targets: {demo: {commands: {build: [[tool, '{target!r}']]}}}",
            "targets: {demo: {commands: {build: [[tool, '{unclosed']]}}}",
            "targets: {demo: {framework: cmake, action_vars: {typo: {port: test}}}}",
            "targets: {demo: {framework: cmake, action_vars: {build: {build_dir: /outside}}}}",
            "targets: {demo: {framework: unknown-sdk}}",
            "targets: {demo: {framework: cmake, board: one, vars: {board: two}}}",
            "targets: {demo: {framework: cmake, vars: {enabled: true}}}",
            "targets: {demo: {framework: cmake, vars: {date: 2026-11-30}}}",
            "targets: {demo: {framework: cmake, vars: {date: 2026-99-99}}}",
            "targets: {demo: {framework: cmake, vars: {value: !!bool invalid}}}",
            "targets: {demo: {framework: cmake, vars: {value: !!timestamp invalid}}}",
            "!!map [x, y]",
            "targets: {demo: {framework: cmake, env: {PATH: 3}}}",
            "targets: {demo: {framework: cmake, env: {'A=B': value}}}",
            "targets: {true: {framework: cmake}}",
            "targets: {demo: {framework: cmake, vars: {42: bad}}}",
            "targets: {demo: {commands: {true: [[tool]]}}}",
            "targets: {demo: {framework: cmake, framework: arduino}}",
            "targets: {demo: {framework: cmake}, demo: {framework: arduino}}",
            "!!python/object/apply:os.system ['touch PWNED']",
        ]
        for config in cases:
            with self.subTest(config=config):
                self.write(config)
                self.cli("build", code=2)
                self.assertFalse((self.project / ".build_ano").exists())
                self.assertFalse((self.project / "PWNED").exists())

    def test_yaml_anchors_allow_per_target_overrides_without_changing_the_base(self):
        self.write("""
targets:
  base: &base
    framework: zephyr
    board: frdm_kl25z
  second: &second
    <<: *base
    board: nucleo_f401re
  third:
    <<: *second
    board: frdm_k64f
""")
        for name, board in (("base", "frdm_kl25z"), ("second", "nucleo_f401re"), ("third", "frdm_k64f")):
            result = self.cli("build", "-t", name, "--dry-run")
            self.assertIn(f"-b {board}", result.stdout)
        self.assertFalse((self.project / ".build_ano").exists())

    def test_invalid_cli_overrides_are_reported(self):
        self.configure({"build": [["tool", "{board}"]]})
        for args in (("--var", "bad"), ("--var", "build_dir=outside"), ("--baud", "-1")):
            with self.subTest(args=args):
                self.cli("build", *args, code=2)

    def test_legacy_configuration_requires_explicit_migration(self):
        (self.project / "ano.ini").write_text("[build]\nboard-model=uno\n")
        result = self.cli("build", code=2)
        self.assertIn("Migrate", result.stderr)
        self.assertFalse((self.project / ".build_ano").exists())

    def test_toml_configuration_points_to_yaml_migration(self):
        (self.project / "ano.toml").write_text('[targets.demo.commands]\nbuild = [["tool"]]\n')
        result = self.cli("build", code=2)
        self.assertIn("ano migrate ano.toml", result.stderr)
        self.assertFalse((self.project / "ano.yaml").exists())

    def test_init_preflights_conflicts_without_overwriting_or_partial_configuration(self):
        existing = self.project / "src" / "src.ino"
        existing.parent.mkdir()
        existing.write_text("user sketch")
        self.cli("init", code=2)
        self.assertEqual(existing.read_text(), "user sketch")
        self.assertFalse((self.project / "ano.yaml").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_init_rejects_a_dangling_parent_symlink_before_writing_any_files(self):
        (self.project / "src").symlink_to(self.root / "missing")
        before = set(self.project.rglob("*"))
        self.cli("init", code=2)
        self.assertEqual(set(self.project.rglob("*")), before)

    def test_every_template_scaffolds_and_resolves_its_actions_without_sdks(self):
        for source in TEMPLATES.iterdir():
            if not (source / "ano.yaml").is_file():
                continue
            with self.subTest(template=source.name):
                destination = self.root / source.name
                self.cli("init", destination, "--template", source.name)
                project = Project.load(destination)
                self.cli("targets", cwd=destination)
                for target, data in project.targets.items():
                    for action in data.commands:
                        before = set(destination.rglob("*"))
                        self.cli("run", action, "-t", target, "-p", "TEST_PORT", "--dry-run", cwd=destination)
                        self.assertEqual(set(destination.rglob("*")), before)
                for original in source.rglob("*"):
                    if original.is_file():
                        self.assertEqual((destination / original.relative_to(source)).read_bytes(), original.read_bytes())

    def test_hardware_example_targets_resolve_explicitly_supplied_board_settings(self):
        source = ROOT / "examples/hardware-targets/ano.yaml"
        shutil.copyfile(source, self.project / "ano.yaml")
        project = Project.load(self.project)
        values = {
            "port": "TEST_PORT", "board": "test-stm32-board", "toolchain": "/test/toolchain.cmake",
            "destination": "user@example.invalid:/tmp/hello", "quartus_project": "DE1_SoC", "chain_file": "reviewed.cdf", "cable": "test-cable",
        }
        flags = [part for key, value in values.items() for part in ("--var", f"{key}={value}")]
        for name, target in project.targets.items():
            for action in target.commands:
                with self.subTest(target=name, action=action):
                    self.cli("run", action, "-t", name, "--dry-run", *flags)
        self.assertFalse((self.project / ".build_ano").exists())

    @unittest.skipUnless(shutil.which("jacket"), "Jacket is required for the Jai host build")
    def test_jacket_starter_builds_and_runs_host_program(self):
        self.cli("init", "--template", "jacket")
        self.cli("run", "check")
        self.cli("build")
        result = self.cli("run", "start")
        self.assertIn("Hello from Arturo!", result.stdout.splitlines())
        self.assertFalse((self.project / ".build_ano/uno").exists())

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("cc"), "CMake and a C compiler are required")
    def test_native_cmake_template_builds_and_executes_a_real_program(self):
        self.cli("init", "--template", "cmake")
        self.cli("build")
        result = self.cli("run", "check")
        self.assertIn("100% tests passed", result.stdout)
        self.cli("clean")
