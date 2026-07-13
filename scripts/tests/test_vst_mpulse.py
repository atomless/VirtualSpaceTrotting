import io
import json
import tempfile
import unittest
from pathlib import Path

from scripts.deploy.vst_mpulse import CLIError, MPulseCLI, parse_args


KEY = "ABCDE-FGHIJ-KLMNO-PQRST-UVWXY"


def registry_text() -> str:
    return json.dumps(
        {
            "schema": "virtual-space-trotting.mpulse-profiles.v2",
            "primary": "dev-alma",
            "profiles": {
                "dev-alma": {
                    "description": "Alma development",
                    "script_base_url": "https://alma.example.com/boomerang/",
                    "api_key": KEY,
                    "enabled": True,
                },
                "tenant-two": {
                    "description": "Second tenant",
                    "script_base_url": "https://two.example.com/boomerang/",
                    "api_key": "12345-67890-ABCDE-FGHIJ-KLMNO",
                    "enabled": True,
                },
                "tenant-off": {
                    "description": "Disabled tenant",
                    "script_base_url": "https://off.example.com/boomerang/",
                    "api_key": "AAAAA-BBBBB-CCCCC-DDDDD-EEEEE",
                    "enabled": False,
                },
            },
        }
    )


class MPulseCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="vst-mpulse-cli-"))
        self.registry_path = self.temp_dir / "mpulse-profiles.json"
        self.registry_path.write_text(registry_text(), encoding="utf-8")
        self.state_dir = self.temp_dir / "state"
        self.state_dir.mkdir()
        self.privileged_calls = []
        self.output = io.StringIO()
        self.cli = MPulseCLI(
            registry_path=self.registry_path,
            state_dir=self.state_dir,
            helper_path=Path("/fixed/vst-mpulse-admin"),
            run_privileged=self.run_privileged,
            run_editor=lambda _path: 0,
            probe=lambda _profile: None,
            verify_public=lambda _registry: None,
            output=self.output,
        )

    def run_privileged(self, args, input_text=None):
        self.privileged_calls.append((list(args), input_text))
        return 0

    def test_list_marks_primary_and_enablement_without_printing_keys(self) -> None:
        self.cli.list_profiles()

        output = self.output.getvalue()
        self.assertIn("P enabled  dev-alma", output)
        self.assertIn("  enabled  tenant-two", output)
        self.assertIn("  disabled tenant-off", output)
        self.assertIn("sha256:", output)
        self.assertNotIn(KEY, output)

    def test_verify_checks_every_enabled_profile_and_complete_public_registry(self) -> None:
        checked = []
        self.cli.probe = lambda profile: checked.append(("probe", profile.name))
        self.cli.verify_public = lambda registry: checked.append(
            ("public", registry.primary, tuple(profile.name for profile in registry.enabled_profiles))
        )

        self.cli.verify()

        self.assertEqual(
            checked,
            [
                ("probe", "dev-alma"),
                ("probe", "tenant-two"),
                ("public", "dev-alma", ("dev-alma", "tenant-two")),
            ],
        )
        self.assertIn("2 enabled profile(s)", self.output.getvalue())

    def test_history_reads_sanitized_registry_transitions(self) -> None:
        (self.state_dir / "history.jsonl").write_text(
            json.dumps(
                {
                    "timestamp": "20260713T120000Z",
                    "actor": "james",
                    "action": "enable",
                    "old_primary": "dev-alma",
                    "new_primary": "dev-alma",
                    "old_enabled": ["dev-alma"],
                    "new_enabled": ["dev-alma", "tenant-two"],
                    "outcome": "success",
                }
            )
            + "\n",
            encoding="utf-8",
        )

        self.cli.show_history()

        output = self.output.getvalue()
        self.assertIn("james enable", output)
        self.assertIn("primary dev-alma -> dev-alma", output)
        self.assertIn("enabled dev-alma -> dev-alma,tenant-two", output)

    def test_registry_validate_does_not_invoke_privileged_helper(self) -> None:
        self.cli.validate_registry_file(self.registry_path)

        self.assertEqual(self.privileged_calls, [])
        self.assertIn("valid", self.output.getvalue())

    def test_edit_validates_probes_enabled_changes_and_pipes_canonical_json(self) -> None:
        def edit(path: Path) -> int:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["profiles"]["third"] = {
                "description": "Third",
                "script_base_url": "https://third.example.com/boomerang/",
                "api_key": "ZZZZZ-YYYYY-XXXXX-WWWWW-VVVVV",
                "enabled": True,
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            return 0

        checked = []
        self.cli.run_editor = edit
        self.cli.probe = lambda profile: checked.append(profile.name)

        self.cli.edit_registry()

        self.assertEqual(checked, ["third"])
        self.assertEqual(self.privileged_calls[0][0], ["install-registry"])
        installed = json.loads(self.privileged_calls[0][1])
        self.assertEqual(installed["profiles"]["third"]["enabled"], True)

    def test_edit_does_not_probe_a_new_disabled_profile(self) -> None:
        def edit(path: Path) -> int:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["profiles"]["third"] = {
                "description": "Third",
                "script_base_url": "https://third.example.com/boomerang/",
                "api_key": "ZZZZZ-YYYYY-XXXXX-WWWWW-VVVVV",
                "enabled": False,
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            return 0

        checked = []
        self.cli.run_editor = edit
        self.cli.probe = lambda profile: checked.append(profile.name)

        self.cli.edit_registry()

        self.assertEqual(checked, [])
        self.assertEqual(self.privileged_calls[0][0], ["install-registry"])

    def test_edit_rejects_invalid_or_unchanged_content(self) -> None:
        self.cli.edit_registry()
        self.assertEqual(self.privileged_calls, [])

        def write_invalid(path: Path) -> int:
            path.write_text("{}", encoding="utf-8")
            return 0

        self.cli.run_editor = write_invalid
        with self.assertRaisesRegex(CLIError, "missing fields"):
            self.cli.edit_registry()
        self.assertEqual(self.privileged_calls, [])

    def test_mutations_use_only_fixed_helper_commands(self) -> None:
        self.cli.enable("tenant-off")
        self.cli.disable("tenant-two")
        self.cli.set_primary("tenant-two")
        self.cli.rollback()

        self.assertEqual(
            self.privileged_calls,
            [
                (["enable", "tenant-off"], None),
                (["disable", "tenant-two"], None),
                (["primary", "tenant-two"], None),
                (["rollback"], None),
            ],
        )

    def test_mutations_reject_unknown_profiles_before_sudo(self) -> None:
        with self.assertRaisesRegex(CLIError, "Unknown"):
            self.cli.enable("missing")
        with self.assertRaisesRegex(CLIError, "Unknown"):
            self.cli.disable("missing")
        with self.assertRaisesRegex(CLIError, "Unknown"):
            self.cli.set_primary("missing")
        self.assertEqual(self.privileged_calls, [])

    def test_parser_exposes_new_commands_and_removes_switching_commands(self) -> None:
        self.assertEqual(parse_args(["enable", "tenant-two"]).command, "enable")
        self.assertEqual(parse_args(["disable", "tenant-two"]).command, "disable")
        self.assertEqual(parse_args(["primary", "tenant-two"]).command, "primary")
        self.assertEqual(parse_args(["edit"]).command, "edit")
        with self.assertRaises(SystemExit):
            parse_args(["switch", "tenant-two"])
        with self.assertRaises(SystemExit):
            parse_args(["current"])


if __name__ == "__main__":
    unittest.main()
