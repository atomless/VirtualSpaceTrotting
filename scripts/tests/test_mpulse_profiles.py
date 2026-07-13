import json
import unittest

from scripts.mpulse_profiles import (
    RegistryError,
    migrate_v1_registry_text,
    parse_registry_text,
    render_browser_config,
)


SCHEMA_V2 = "virtual-space-trotting.mpulse-profiles.v2"
KEY = "ABCDE-FGHIJ-KLMNO-PQRST-UVWXY"
VALID_PROFILE = {
    "description": "Alma development tenant",
    "script_base_url": "https://collector.example.com/boomerang/",
    "api_key": KEY,
    "enabled": True,
}


def registry_text(*, profiles=None, primary="dev-alma", schema=SCHEMA_V2) -> str:
    return json.dumps(
        {
            "schema": schema,
            "primary": primary,
            "profiles": profiles or {"dev-alma": VALID_PROFILE},
        }
    )


class MPulseProfilesTests(unittest.TestCase):
    def test_parses_v2_registry_and_derives_profile_urls(self) -> None:
        registry = parse_registry_text(registry_text())

        profile = registry.profile("dev-alma")

        self.assertEqual(registry.primary, "dev-alma")
        self.assertEqual(registry.primary_profile, profile)
        self.assertEqual(profile.enabled, True)
        self.assertEqual(
            profile.script_url,
            "https://collector.example.com/boomerang/ABCDE-FGHIJ-KLMNO-PQRST-UVWXY",
        )
        self.assertEqual(profile.config_url, "https://collector.example.com/api/config.json")

    def test_exposes_enabled_and_secondary_profiles_in_stable_order(self) -> None:
        profiles = {
            "tenant-z": {
                **VALID_PROFILE,
                "script_base_url": "https://z.example.com/boomerang/",
                "enabled": True,
            },
            "tenant-off": {
                **VALID_PROFILE,
                "script_base_url": "https://off.example.com/boomerang/",
                "enabled": False,
            },
            "tenant-a": {
                **VALID_PROFILE,
                "script_base_url": "https://a.example.com/boomerang/",
                "enabled": True,
            },
        }

        registry = parse_registry_text(registry_text(profiles=profiles, primary="tenant-z"))

        self.assertEqual([profile.name for profile in registry.enabled_profiles], ["tenant-a", "tenant-z"])
        self.assertEqual([profile.name for profile in registry.secondary_profiles], ["tenant-a"])

    def test_requires_an_existing_enabled_primary_and_enabled_profile(self) -> None:
        disabled = {**VALID_PROFILE, "enabled": False}
        cases = (
            (registry_text(primary="missing"), "primary"),
            (registry_text(profiles={"dev-alma": disabled}), "enabled"),
        )
        for text, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(RegistryError, message):
                parse_registry_text(text)

    def test_requires_explicit_boolean_enabled_and_exact_fields(self) -> None:
        cases = (
            ({key: value for key, value in VALID_PROFILE.items() if key != "enabled"}, "missing"),
            ({**VALID_PROFILE, "enabled": "yes"}, "enabled"),
            ({**VALID_PROFILE, "extra": "value"}, "unknown"),
        )
        for profile, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(RegistryError, message):
                parse_registry_text(registry_text(profiles={"dev-alma": profile}))

    def test_transforms_enablement_and_primary_without_mutating_original(self) -> None:
        profiles = {
            "one": {**VALID_PROFILE, "script_base_url": "https://one.example.com/boomerang/"},
            "two": {
                **VALID_PROFILE,
                "script_base_url": "https://two.example.com/boomerang/",
                "enabled": False,
            },
        }
        original = parse_registry_text(registry_text(profiles=profiles, primary="one"))

        enabled = original.with_enabled("two", True)
        selected = enabled.with_primary("two")
        disabled = selected.with_enabled("one", False)

        self.assertEqual(original.profile("two").enabled, False)
        self.assertEqual(enabled.profile("two").enabled, True)
        self.assertEqual(selected.primary, "two")
        self.assertEqual([profile.name for profile in disabled.enabled_profiles], ["two"])

    def test_rejects_disabling_primary_final_profile_or_selecting_disabled_profile(self) -> None:
        profiles = {
            "one": {**VALID_PROFILE, "script_base_url": "https://one.example.com/boomerang/"},
            "two": {
                **VALID_PROFILE,
                "script_base_url": "https://two.example.com/boomerang/",
                "enabled": False,
            },
        }
        registry = parse_registry_text(registry_text(profiles=profiles, primary="one"))

        with self.assertRaisesRegex(RegistryError, "primary"):
            registry.with_enabled("one", False)
        with self.assertRaisesRegex(RegistryError, "enabled"):
            registry.with_primary("two")
        with self.assertRaisesRegex(RegistryError, "Unknown"):
            registry.with_enabled("missing", True)

    def test_migrates_v1_with_only_the_selected_profile_enabled(self) -> None:
        v1 = json.dumps(
            {
                "schema": "virtual-space-trotting.mpulse-profiles.v1",
                "profiles": {
                    "one": {key: value for key, value in VALID_PROFILE.items() if key != "enabled"},
                    "two": {
                        **{key: value for key, value in VALID_PROFILE.items() if key != "enabled"},
                        "script_base_url": "https://two.example.com/boomerang/",
                    },
                },
            }
        )

        migrated = migrate_v1_registry_text(v1, primary="two")

        self.assertEqual(migrated.primary, "two")
        self.assertEqual(migrated.profile("one").enabled, False)
        self.assertEqual(migrated.profile("two").enabled, True)
        self.assertEqual(json.loads(migrated.canonical_json())["schema"], SCHEMA_V2)

    def test_migration_rejects_invalid_v1_or_unknown_selected_profile(self) -> None:
        with self.assertRaisesRegex(RegistryError, "v1"):
            migrate_v1_registry_text(registry_text(), primary="dev-alma")
        v1 = json.dumps(
            {
                "schema": "virtual-space-trotting.mpulse-profiles.v1",
                "profiles": {
                    "one": {key: value for key, value in VALID_PROFILE.items() if key != "enabled"}
                },
            }
        )
        with self.assertRaisesRegex(RegistryError, "Unknown"):
            migrate_v1_registry_text(v1, primary="missing")

    def test_rejects_unknown_schema_empty_profiles_and_duplicate_keys(self) -> None:
        with self.assertRaisesRegex(RegistryError, "schema"):
            parse_registry_text(registry_text(schema="unknown"))
        with self.assertRaisesRegex(RegistryError, "at least one profile"):
            parse_registry_text(json.dumps({"schema": SCHEMA_V2, "primary": "one", "profiles": {}}))
        duplicate = (
            '{"schema":"virtual-space-trotting.mpulse-profiles.v2","primary":"dev-alma","profiles":{'
            '"dev-alma":{"description":"one","script_base_url":"https://one.example/boomerang/",'
            '"api_key":"ABCDE-FGHIJ-KLMNO-PQRST-UVWXY","enabled":true},'
            '"dev-alma":{"description":"two","script_base_url":"https://two.example/boomerang/",'
            '"api_key":"ABCDE-FGHIJ-KLMNO-PQRST-UVWXY","enabled":true}}}'
        )
        with self.assertRaisesRegex(RegistryError, "duplicate"):
            parse_registry_text(duplicate)

    def test_rejects_invalid_profile_names_urls_keys_and_descriptions(self) -> None:
        for name in ("Dev-Alma", "dev_alma", "-dev", "dev-", "", "a" * 65):
            with self.subTest(name=name), self.assertRaisesRegex(RegistryError, "profile name"):
                parse_registry_text(registry_text(profiles={name: VALID_PROFILE}, primary=name))

        urls = (
            "http://collector.example.com/boomerang/",
            "https://user@collector.example.com/boomerang/",
            "https://collector.example.com/boomerang/?mode=test",
            "https://collector.example.com/boomerang/#fragment",
            "https://collector.example.com/not-boomerang/",
            "https:///boomerang/",
        )
        for url in urls:
            profile = {**VALID_PROFILE, "script_base_url": url}
            with self.subTest(url=url), self.assertRaisesRegex(RegistryError, "script_base_url"):
                parse_registry_text(registry_text(profiles={"dev-alma": profile}))

        cases = (
            ({**VALID_PROFILE, "api_key": "not-a-key"}, "api_key"),
            ({**VALID_PROFILE, "description": "x" * 201}, "description"),
        )
        for profile, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(RegistryError, message):
                parse_registry_text(registry_text(profiles={"dev-alma": profile}))

    def test_rejects_unknown_top_level_fields_and_invalid_json(self) -> None:
        payload = json.loads(registry_text())
        payload["extra"] = True
        with self.assertRaisesRegex(RegistryError, "unknown"):
            parse_registry_text(json.dumps(payload))
        with self.assertRaisesRegex(RegistryError, "valid JSON"):
            parse_registry_text("{")

    def test_renders_only_enabled_profiles_in_deterministic_browser_configuration(self) -> None:
        profiles = {
            "primary": {
                **VALID_PROFILE,
                "script_base_url": "https://primary.example.com/boomerang/",
            },
            "secondary": {
                **VALID_PROFILE,
                "script_base_url": "https://secondary.example.com/boomerang/",
                "api_key": "12345-67890-ABCDE-FGHIJ-KLMNO",
            },
            "disabled": {
                **VALID_PROFILE,
                "script_base_url": "https://disabled.example.com/boomerang/",
                "enabled": False,
            },
        }
        registry = parse_registry_text(registry_text(profiles=profiles, primary="primary"))

        script = render_browser_config(registry)

        self.assertIn("window.VST_MPULSE_CONFIG", script)
        self.assertIn('"primary":"primary"', script)
        self.assertLess(script.index('"name":"primary"'), script.index('"name":"secondary"'))
        self.assertNotIn("disabled.example.com", script)
        self.assertNotIn('"name":"disabled"', script)
        self.assertIn("Object.freeze", script)

    def test_canonical_json_is_stable_and_contains_complete_runtime_state(self) -> None:
        registry = parse_registry_text(registry_text())

        canonical = registry.canonical_json()

        payload = json.loads(canonical)
        self.assertEqual(canonical.endswith("\n"), True)
        self.assertEqual(payload["primary"], "dev-alma")
        self.assertEqual(payload["profiles"]["dev-alma"], VALID_PROFILE)


if __name__ == "__main__":
    unittest.main()
