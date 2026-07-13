"""Validation, migration, and rendering for host-managed mPulse profiles."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Mapping, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit


REGISTRY_SCHEMA = "virtual-space-trotting.mpulse-profiles.v2"
LEGACY_REGISTRY_SCHEMA = "virtual-space-trotting.mpulse-profiles.v1"
PROFILE_NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
API_KEY_RE = re.compile(r"[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){4}")
TOP_LEVEL_FIELDS = {"schema", "primary", "profiles"}
LEGACY_TOP_LEVEL_FIELDS = {"schema", "profiles"}
PROFILE_FIELDS = {"description", "script_base_url", "api_key", "enabled"}
LEGACY_PROFILE_FIELDS = {"description", "script_base_url", "api_key"}


class RegistryError(ValueError):
    """Raised when an mPulse registry is invalid."""


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    script_base_url: str
    api_key: str
    enabled: bool

    @property
    def script_url(self) -> str:
        return f"{self.script_base_url}{self.api_key}"

    @property
    def config_url(self) -> str:
        parsed = urlsplit(self.script_base_url)
        return urlunsplit((parsed.scheme, parsed.netloc, "/api/config.json", "", ""))

    def as_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "script_base_url": self.script_base_url,
            "api_key": self.api_key,
            "enabled": self.enabled,
        }


@dataclass(frozen=True)
class Registry:
    primary: str
    profiles: Mapping[str, Profile]

    def profile(self, name: str) -> Profile:
        try:
            return self.profiles[name]
        except KeyError as exc:
            raise RegistryError(f"Unknown mPulse profile: {name}") from exc

    @property
    def primary_profile(self) -> Profile:
        return self.profile(self.primary)

    @property
    def enabled_profiles(self) -> tuple[Profile, ...]:
        return tuple(profile for _, profile in sorted(self.profiles.items()) if profile.enabled)

    @property
    def secondary_profiles(self) -> tuple[Profile, ...]:
        return tuple(profile for profile in self.enabled_profiles if profile.name != self.primary)

    def with_enabled(self, name: str, enabled: bool) -> "Registry":
        profile = self.profile(name)
        if profile.enabled == enabled:
            return self
        if not enabled and name == self.primary:
            raise RegistryError(f"Cannot disable primary mPulse profile: {name}")
        profiles = dict(self.profiles)
        profiles[name] = replace(profile, enabled=enabled)
        return _validated_registry(self.primary, profiles)

    def with_primary(self, name: str) -> "Registry":
        profile = self.profile(name)
        if not profile.enabled:
            raise RegistryError(f"Primary mPulse profile must be enabled: {name}")
        if name == self.primary:
            return self
        return _validated_registry(name, dict(self.profiles))

    def canonical_json(self) -> str:
        payload = {
            "schema": REGISTRY_SCHEMA,
            "primary": self.primary,
            "profiles": {name: profile.as_dict() for name, profile in sorted(self.profiles.items())},
        }
        return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _reject_duplicate_keys(pairs: Sequence[Tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RegistryError(f"Registry contains duplicate JSON key: {key}")
        result[key] = value
    return result


def _require_exact_fields(payload: Mapping[str, Any], allowed: set[str], context: str) -> None:
    unknown = set(payload) - allowed
    missing = allowed - set(payload)
    if unknown:
        raise RegistryError(f"{context} contains unknown fields: {', '.join(sorted(unknown))}")
    if missing:
        raise RegistryError(f"{context} is missing fields: {', '.join(sorted(missing))}")


def _load_json(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except RegistryError:
        raise
    except (json.JSONDecodeError, TypeError) as exc:
        raise RegistryError("Registry must be valid JSON") from exc


def _parse_profile(name: str, payload: Any, *, legacy: bool = False) -> Profile:
    if not PROFILE_NAME_RE.fullmatch(name):
        raise RegistryError(f"Invalid profile name: {name!r}")
    if not isinstance(payload, dict):
        raise RegistryError(f"Profile {name!r} must be an object")
    fields = LEGACY_PROFILE_FIELDS if legacy else PROFILE_FIELDS
    _require_exact_fields(payload, fields, f"Profile {name!r}")

    description = payload["description"]
    if not isinstance(description, str) or not 1 <= len(description) <= 200:
        raise RegistryError(f"Profile {name!r} description must contain 1-200 characters")

    api_key = payload["api_key"]
    if not isinstance(api_key, str) or not API_KEY_RE.fullmatch(api_key):
        raise RegistryError(f"Profile {name!r} api_key has an invalid format")

    script_base_url = payload["script_base_url"]
    if not isinstance(script_base_url, str):
        raise RegistryError(f"Profile {name!r} script_base_url must be a string")
    parsed_url = urlsplit(script_base_url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.query
        or parsed_url.fragment
        or not parsed_url.path.endswith("/boomerang/")
    ):
        raise RegistryError(f"Profile {name!r} script_base_url is not a safe Boomerang HTTPS endpoint")

    enabled = payload.get("enabled", False)
    if not isinstance(enabled, bool):
        raise RegistryError(f"Profile {name!r} enabled must be a Boolean")

    return Profile(
        name=name,
        description=description,
        script_base_url=script_base_url,
        api_key=api_key,
        enabled=enabled,
    )


def _validated_registry(primary: str, profiles: Mapping[str, Profile]) -> Registry:
    if not isinstance(primary, str) or primary not in profiles:
        raise RegistryError(f"Registry primary must name an existing profile: {primary!r}")
    if not profiles[primary].enabled:
        raise RegistryError(f"Registry primary profile must be enabled: {primary}")
    if not any(profile.enabled for profile in profiles.values()):
        raise RegistryError("Registry must define at least one enabled profile")
    return Registry(primary=primary, profiles=MappingProxyType(dict(profiles)))


def parse_registry_text(text: str) -> Registry:
    payload = _load_json(text)
    if not isinstance(payload, dict):
        raise RegistryError("Registry must be a JSON object")
    _require_exact_fields(payload, TOP_LEVEL_FIELDS, "Registry")
    if payload["schema"] != REGISTRY_SCHEMA:
        raise RegistryError(f"Unsupported registry schema: {payload['schema']!r}")
    profiles_payload = payload["profiles"]
    if not isinstance(profiles_payload, dict) or not profiles_payload:
        raise RegistryError("Registry must define at least one profile")
    profiles = {name: _parse_profile(name, value) for name, value in profiles_payload.items()}
    return _validated_registry(payload["primary"], profiles)


def migrate_v1_registry_text(text: str, *, primary: str) -> Registry:
    payload = _load_json(text)
    if not isinstance(payload, dict):
        raise RegistryError("Legacy v1 registry must be a JSON object")
    _require_exact_fields(payload, LEGACY_TOP_LEVEL_FIELDS, "Legacy v1 registry")
    if payload["schema"] != LEGACY_REGISTRY_SCHEMA:
        raise RegistryError("Expected a legacy v1 mPulse registry")
    profiles_payload = payload["profiles"]
    if not isinstance(profiles_payload, dict) or not profiles_payload:
        raise RegistryError("Legacy v1 registry must define at least one profile")
    if primary not in profiles_payload:
        raise RegistryError(f"Unknown mPulse profile: {primary}")
    profiles = {
        name: replace(_parse_profile(name, value, legacy=True), enabled=name == primary)
        for name, value in profiles_payload.items()
    }
    return _validated_registry(primary, profiles)


def render_browser_config(registry: Registry) -> str:
    payload = {
        "primary": registry.primary,
        "profiles": [
            {
                "apiKey": profile.api_key,
                "name": profile.name,
                "scriptBaseUrl": profile.script_base_url,
            }
            for profile in registry.enabled_profiles
        ],
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return (
        "window.VST_MPULSE_CONFIG = (function (config) {\n"
        "  for (var index = 0; index < config.profiles.length; index += 1) {\n"
        "    Object.freeze(config.profiles[index]);\n"
        "  }\n"
        "  Object.freeze(config.profiles);\n"
        "  return Object.freeze(config);\n"
        f"}})({serialized});\n"
    )
