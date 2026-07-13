import fcntl
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.deploy.vst_mpulse_admin import AdminError, MPulseAdmin, make_profile_probe
from scripts.mpulse_profiles import parse_registry_text


KEY = "ABCDE-FGHIJ-KLMNO-PQRST-UVWXY"


def profile(name: str, *, enabled: bool) -> dict:
    return {
        "description": f"Profile {name}",
        "script_base_url": f"https://{name}.example.com/boomerang/",
        "api_key": KEY,
        "enabled": enabled,
    }


def registry_text(*, primary: str = "one", enabled: tuple[str, ...] = ("one",), names=None) -> str:
    names = names or ("one", "two")
    return json.dumps(
        {
            "schema": "virtual-space-trotting.mpulse-profiles.v2",
            "primary": primary,
            "profiles": {name: profile(name, enabled=name in enabled) for name in names},
        }
    )


def legacy_registry_text(*names: str) -> str:
    return json.dumps(
        {
            "schema": "virtual-space-trotting.mpulse-profiles.v1",
            "profiles": {
                name: {
                    "description": f"Profile {name}",
                    "script_base_url": f"https://{name}.example.com/boomerang/",
                    "api_key": KEY,
                }
                for name in names
            },
        }
    )


class MPulseAdminTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="vst-mpulse-admin-"))
        self.registry_path = self.temp_dir / "etc" / "mpulse-profiles.json"
        self.state_dir = self.temp_dir / "state"
        self.public_dir = self.temp_dir / "public"
        self.lock_path = self.temp_dir / "run" / "vst-mpulse.lock"
        self.probes = []
        self.verifications = []
        self.audits = []
        self.clock_value = 0
        self.admin = MPulseAdmin(
            registry_path=self.registry_path,
            state_dir=self.state_dir,
            public_dir=self.public_dir,
            lock_path=self.lock_path,
            probe=lambda item: self.probes.append(item.name),
            verify=lambda registry: self.verifications.append(
                (registry.primary, tuple(item.name for item in registry.enabled_profiles))
            ),
            audit=self.audits.append,
            clock=self.clock,
            apply_ownership=lambda _path, _kind: None,
            backup_limit=2,
        )

    def clock(self) -> str:
        self.clock_value += 1
        return f"20260713T12000{self.clock_value:02d}Z"

    def install(self, **kwargs) -> None:
        self.admin.install_registry(registry_text(**kwargs), actor="james")

    def registry_payload(self) -> dict:
        return json.loads(self.registry_path.read_text(encoding="utf-8"))

    def test_install_publishes_canonical_registry_and_all_enabled_profiles(self) -> None:
        self.install(enabled=("one", "two"))

        payload = self.registry_payload()
        self.assertEqual(payload["primary"], "one")
        self.assertEqual(self.probes, ["one", "two"])
        self.assertEqual(self.verifications, [("one", ("one", "two"))])
        browser_config = (self.public_dir / "mpulse-config.js").read_text(encoding="utf-8")
        self.assertIn('"name":"one"', browser_config)
        self.assertIn('"name":"two"', browser_config)
        self.assertEqual(self.registry_path.stat().st_mode & 0o777, 0o640)
        self.assertEqual((self.public_dir / "mpulse-config.js").stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.audits[-1]["action"], "install-registry")
        self.assertNotIn(KEY, json.dumps(self.audits))

    @patch("scripts.deploy.vst_mpulse_admin.urllib.request.urlopen")
    def test_profile_probe_checks_script_and_tenant_configuration(self, urlopen) -> None:
        class Headers:
            def get_content_type(self):
                return "application/javascript"

            def get(self, name, default=None):
                return "*" if name.lower() == "access-control-allow-origin" else default

        class Response:
            status = 200
            headers = Headers()

            def __init__(self, body: bytes):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _limit=None):
                return self.body

        config = {
            "h.key": KEY,
            "h.d": "site.example",
            "h.t": 123,
            "h.cr": "crumb",
            "session_id": "session",
            "beacon_url": "//collector.akstat.io/",
        }
        urlopen.side_effect = [Response(b"window.BOOMR = {};"), Response(json.dumps(config).encode())]
        item = parse_registry_text(registry_text(names=("one",))).primary_profile

        make_profile_probe("https://site.example")(item)

        requests = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertEqual(requests[0], item.script_url)
        self.assertIn("https://one.example.com/api/config.json?", requests[1])
        self.assertIn("key=ABCDE-FGHIJ-KLMNO-PQRST-UVWXY", requests[1])
        self.assertIn("d=site.example", requests[1])

    @patch("scripts.deploy.vst_mpulse_admin.urllib.request.urlopen")
    def test_profile_probe_rejects_config_for_another_domain_or_invalid_timestamp(self, urlopen) -> None:
        class Headers:
            def get_content_type(self):
                return "application/javascript"

            def get(self, name, default=None):
                return "*" if name.lower() == "access-control-allow-origin" else default

        class Response:
            status = 200
            headers = Headers()

            def __init__(self, body: bytes):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _limit=None):
                return self.body

        item = parse_registry_text(registry_text(names=("one",))).primary_profile
        base_config = {
            "h.key": KEY,
            "h.d": "site.example",
            "h.t": 123,
            "h.cr": "crumb",
            "session_id": "session",
            "beacon_url": "//collector.akstat.io/",
        }

        for override in ({"h.d": "other.example"}, {"h.t": True}):
            with self.subTest(override=override):
                config = {**base_config, **override}
                urlopen.side_effect = [
                    Response(b"window.BOOMR = {};"),
                    Response(json.dumps(config).encode()),
                ]
                with self.assertRaises(AdminError):
                    make_profile_probe("https://site.example")(item)

        class NoCorsHeaders(Headers):
            def get(self, name, default=None):
                return default

        no_cors_response = Response(json.dumps(base_config).encode())
        no_cors_response.headers = NoCorsHeaders()
        urlopen.side_effect = [Response(b"window.BOOMR = {};"), no_cors_response]
        with self.assertRaises(AdminError):
            make_profile_probe("https://site.example")(item)

    def test_enable_probes_and_publishes_the_new_destination(self) -> None:
        self.install()
        self.probes.clear()

        self.admin.enable("two", actor="james")

        self.assertEqual(self.probes, ["two"])
        self.assertEqual(self.registry_payload()["profiles"]["two"]["enabled"], True)
        self.assertIn('"name":"two"', (self.public_dir / "mpulse-config.js").read_text(encoding="utf-8"))
        self.assertEqual(self.audits[-1]["action"], "enable")

    def test_disable_removes_a_secondary_but_rejects_the_primary(self) -> None:
        self.install(enabled=("one", "two"))

        self.admin.disable("two", actor="james")

        self.assertEqual(self.registry_payload()["profiles"]["two"]["enabled"], False)
        self.assertNotIn('"name":"two"', (self.public_dir / "mpulse-config.js").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(AdminError, "primary"):
            self.admin.disable("one", actor="james")

    def test_primary_selects_only_an_enabled_profile(self) -> None:
        self.install(enabled=("one", "two"))
        self.probes.clear()

        self.admin.set_primary("two", actor="james")

        self.assertEqual(self.probes, ["two"])
        self.assertEqual(self.registry_payload()["primary"], "two")
        self.assertEqual(self.audits[-1]["action"], "primary")

        self.admin.disable("one", actor="james")
        with self.assertRaisesRegex(AdminError, "enabled"):
            self.admin.set_primary("one", actor="james")

    def test_probe_failure_leaves_registry_and_public_config_unchanged(self) -> None:
        self.install()
        old_registry = self.registry_path.read_bytes()
        old_config = (self.public_dir / "mpulse-config.js").read_bytes()
        self.admin.probe = lambda _profile: (_ for _ in ()).throw(AdminError("probe failed"))

        with self.assertRaisesRegex(AdminError, "probe failed"):
            self.admin.enable("two", actor="james")

        self.assertEqual(self.registry_path.read_bytes(), old_registry)
        self.assertEqual((self.public_dir / "mpulse-config.js").read_bytes(), old_config)

    def test_verification_failure_restores_registry_and_public_config(self) -> None:
        self.install()
        old_registry = self.registry_path.read_bytes()
        old_config = (self.public_dir / "mpulse-config.js").read_bytes()
        self.admin.verify = lambda registry: (
            (_ for _ in ()).throw(AdminError("public verification failed"))
            if registry.profile("two").enabled
            else None
        )

        with self.assertRaisesRegex(AdminError, "public verification failed"):
            self.admin.enable("two", actor="james")

        self.assertEqual(self.registry_path.read_bytes(), old_registry)
        self.assertEqual((self.public_dir / "mpulse-config.js").read_bytes(), old_config)
        self.assertEqual(self.audits[-1]["outcome"], "rolled-back")

    def test_rollback_restores_the_previous_complete_registry_snapshot(self) -> None:
        self.install()
        self.admin.enable("two", actor="james")
        self.admin.set_primary("two", actor="james")

        self.admin.rollback(actor="james")

        payload = self.registry_payload()
        self.assertEqual(payload["primary"], "one")
        self.assertEqual(payload["profiles"]["one"]["enabled"], True)
        self.assertEqual(payload["profiles"]["two"]["enabled"], True)
        self.assertEqual(self.audits[-1]["action"], "rollback")

    def test_rollback_without_a_valid_v2_snapshot_is_rejected(self) -> None:
        self.install()
        for path in (self.state_dir / "registry-backups").glob("*.json"):
            path.unlink()

        with self.assertRaisesRegex(AdminError, "snapshot"):
            self.admin.rollback(actor="james")

    def test_migrates_v1_using_active_profile_and_removes_legacy_selection(self) -> None:
        self.registry_path.parent.mkdir(parents=True)
        self.registry_path.write_text(legacy_registry_text("one", "two"), encoding="utf-8")
        self.state_dir.mkdir(parents=True)
        (self.state_dir / "active-profile").write_text("two\n", encoding="utf-8")
        (self.state_dir / "previous-profile").write_text("one\n", encoding="utf-8")

        self.admin.migrate_v1(actor="james")

        payload = self.registry_payload()
        self.assertEqual(payload["schema"], "virtual-space-trotting.mpulse-profiles.v2")
        self.assertEqual(payload["primary"], "two")
        self.assertEqual(payload["profiles"]["one"]["enabled"], False)
        self.assertEqual(payload["profiles"]["two"]["enabled"], True)
        self.assertFalse((self.state_dir / "active-profile").exists())
        self.assertFalse((self.state_dir / "previous-profile").exists())

    def test_publish_probes_and_verifies_existing_registry(self) -> None:
        self.registry_path.parent.mkdir(parents=True)
        self.registry_path.write_text(registry_text(enabled=("one", "two")), encoding="utf-8")

        self.admin.publish(actor="james")

        self.assertEqual(self.probes, ["one", "two"])
        self.assertEqual(self.verifications, [("one", ("one", "two"))])
        self.assertTrue((self.public_dir / "mpulse-config.js").exists())

    def test_registry_install_backs_up_and_rotates_previous_versions(self) -> None:
        self.install()
        self.admin.install_registry(registry_text(enabled=("one", "two")), actor="james")
        self.admin.install_registry(
            registry_text(primary="two", enabled=("one", "two")), actor="james"
        )
        self.admin.install_registry(
            registry_text(primary="two", enabled=("two",)), actor="james"
        )

        backups = sorted((self.state_dir / "registry-backups").glob("*.json"))
        self.assertEqual(len(backups), 2)

    def test_failed_transition_preserves_all_existing_backups(self) -> None:
        self.install()
        self.admin.enable("two", actor="james")
        self.admin.set_primary("two", actor="james")
        before = {
            path.name: path.read_bytes()
            for path in (self.state_dir / "registry-backups").glob("*.json")
        }
        self.admin.verify = lambda _registry: (_ for _ in ()).throw(AdminError("verification failed"))

        with self.assertRaisesRegex(AdminError, "verification failed"):
            self.admin.disable("one", actor="james")

        after = {
            path.name: path.read_bytes()
            for path in (self.state_dir / "registry-backups").glob("*.json")
        }
        self.assertEqual(after, before)

    def test_mutation_refuses_to_wait_on_existing_lock(self) -> None:
        self.lock_path.parent.mkdir(parents=True)
        with self.lock_path.open("w", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(AdminError, "in progress"):
                self.install()

    def test_idempotent_enable_verifies_without_rewriting_history(self) -> None:
        self.install()
        history_before = (self.state_dir / "history.jsonl").read_text(encoding="utf-8")

        self.admin.enable("one", actor="james")

        self.assertEqual((self.state_dir / "history.jsonl").read_text(encoding="utf-8"), history_before)
        self.assertEqual(self.verifications[-1], ("one", ("one",)))


if __name__ == "__main__":
    unittest.main()
