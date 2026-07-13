#!/usr/bin/env python3
"""Privileged state transitions for host-managed mPulse profiles."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Sequence
from urllib.parse import urlencode, urlsplit

try:
    from scripts.mpulse_profiles import (
        Profile,
        Registry,
        RegistryError,
        migrate_v1_registry_text,
        parse_registry_text,
        render_browser_config,
    )
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mpulse_profiles import (
        Profile,
        Registry,
        RegistryError,
        migrate_v1_registry_text,
        parse_registry_text,
        render_browser_config,
    )


DEFAULT_REGISTRY_PATH = Path("/etc/opt/virtual-space-trotting/mpulse-profiles.json")
DEFAULT_ADMIN_CONFIG_PATH = Path("/etc/opt/virtual-space-trotting/mpulse-admin.json")
DEFAULT_STATE_DIR = Path("/var/opt/virtual-space-trotting/mpulse/state")
DEFAULT_PUBLIC_DIR = Path("/var/opt/virtual-space-trotting/mpulse/public")
DEFAULT_LOCK_PATH = Path("/run/lock/vst-mpulse.lock")


class AdminError(RuntimeError):
    """Raised when a privileged profile operation cannot complete safely."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def default_probe(profile: Profile) -> None:
    request = urllib.request.Request(
        profile.script_url,
        headers={"Accept": "application/javascript", "User-Agent": "VirtualSpaceTrotting-mPulse-Admin/2"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            content_type = response.headers.get_content_type()
            body = response.read(4096)
    except Exception as exc:
        raise AdminError(f"Boomerang endpoint probe failed for profile {profile.name!r}: {exc}") from exc
    if content_type not in {"application/javascript", "text/javascript"} and b"BOOMR" not in body:
        raise AdminError(f"Boomerang endpoint for profile {profile.name!r} did not return JavaScript")


def make_profile_probe(public_base_url: str) -> Callable[[Profile], None]:
    public_url = urlsplit(public_base_url)
    public_host = public_url.hostname
    if public_url.scheme != "https" or not public_host:
        raise AdminError("Administrator public_base_url must be an HTTPS origin")
    public_origin = f"{public_url.scheme}://{public_url.netloc}"

    def probe(profile: Profile) -> None:
        default_probe(profile)
        query = urlencode({"key": profile.api_key, "d": public_host, "acao": ""})
        request = urllib.request.Request(
            f"{profile.config_url}?{query}",
            headers={
                "Accept": "application/json",
                "Origin": public_origin,
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
                ),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.loads(response.read(65536))
                allowed_origin = response.headers.get("Access-Control-Allow-Origin", "")
        except Exception as exc:
            raise AdminError(
                f"mPulse configuration probe failed for profile {profile.name!r}: {exc}"
            ) from exc
        if allowed_origin not in {"*", public_origin}:
            raise AdminError(
                f"mPulse configuration for profile {profile.name!r} does not allow the public browser origin"
            )
        required_strings = ("h.d", "h.cr", "session_id", "beacon_url")
        if (
            not isinstance(payload, dict)
            or payload.get("h.key") != profile.api_key
            or payload.get("h.d") != public_host
            or not isinstance(payload.get("h.t"), (int, float))
            or isinstance(payload.get("h.t"), bool)
            or not math.isfinite(payload["h.t"])
            or any(not isinstance(payload.get(field), str) or not payload[field] for field in required_strings)
        ):
            raise AdminError(f"mPulse configuration for profile {profile.name!r} is incomplete")
        beacon_url = payload["beacon_url"]
        collector = urlsplit(f"https:{beacon_url}" if beacon_url.startswith("//") else beacon_url)
        if (
            collector.scheme != "https"
            or not collector.hostname
            or collector.username is not None
            or collector.password is not None
            or collector.query
            or collector.fragment
        ):
            raise AdminError(f"mPulse configuration for profile {profile.name!r} returned an unsafe collector")

    return probe


def make_public_verifier(public_base_url: str) -> Callable[[Registry], None]:
    base_url = public_base_url.rstrip("/")

    def verify(registry: Registry) -> None:
        expected = render_browser_config(registry).encode("utf-8")
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=8) as response:
                if response.status != 200:
                    raise AdminError(f"Public health returned HTTP {response.status}")
            request = urllib.request.Request(
                f"{base_url}/mpulse-config.js",
                headers={"Cache-Control": "no-cache", "User-Agent": "VirtualSpaceTrotting-mPulse-Admin/2"},
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                body = response.read()
                cache_control = response.headers.get("Cache-Control", "")
        except AdminError:
            raise
        except Exception as exc:
            raise AdminError(f"Public mPulse verification failed: {exc}") from exc
        if body != expected:
            raise AdminError("Public mPulse configuration does not match the enabled profile registry")
        if "no-store" not in cache_control.lower():
            raise AdminError("Public mPulse configuration is missing Cache-Control: no-store")

    return verify


def default_audit(event: dict[str, Any]) -> None:
    subprocess.run(
        ["systemd-cat", "--identifier=vst-mpulse", "--priority=notice"],
        input=json.dumps(event, sort_keys=True) + "\n",
        text=True,
        check=False,
    )


def default_ownership(path: Path, kind: str) -> None:
    group = "caddy" if kind == "public" else "vst-mpulse-operators"
    shutil.chown(path, user="root", group=group)


class MPulseAdmin:
    def __init__(
        self,
        *,
        registry_path: Path = DEFAULT_REGISTRY_PATH,
        state_dir: Path = DEFAULT_STATE_DIR,
        public_dir: Path = DEFAULT_PUBLIC_DIR,
        lock_path: Path = DEFAULT_LOCK_PATH,
        probe: Callable[[Profile], None] = default_probe,
        verify: Optional[Callable[[Registry], None]] = None,
        audit: Callable[[dict[str, Any]], None] = default_audit,
        clock: Callable[[], str] = utc_now,
        apply_ownership: Callable[[Path, str], None] = default_ownership,
        backup_limit: int = 10,
    ) -> None:
        self.registry_path = Path(registry_path)
        self.state_dir = Path(state_dir)
        self.public_dir = Path(public_dir)
        self.lock_path = Path(lock_path)
        self.probe = probe
        self.verify = verify or (lambda _registry: None)
        self.audit = audit
        self.clock = clock
        self.apply_ownership = apply_ownership
        self.backup_limit = backup_limit

    @property
    def active_path(self) -> Path:
        return self.state_dir / "active-profile"

    @property
    def previous_path(self) -> Path:
        return self.state_dir / "previous-profile"

    @property
    def history_path(self) -> Path:
        return self.state_dir / "history.jsonl"

    @property
    def browser_config_path(self) -> Path:
        return self.public_dir / "mpulse-config.js"

    @property
    def backups_dir(self) -> Path:
        return self.state_dir / "registry-backups"

    @contextmanager
    def _mutation_lock(self) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise AdminError("Another mPulse profile operation is in progress") from exc
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _atomic_write(self, path: Path, content: bytes, *, mode: int, kind: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.chmod(temporary_path, mode)
            self.apply_ownership(temporary_path, kind)
            os.replace(temporary_path, path)
            directory_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            temporary_path.unlink(missing_ok=True)

    def _read_optional(self, path: Path) -> Optional[bytes]:
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def _restore_optional(self, path: Path, content: Optional[bytes], *, mode: int, kind: str) -> None:
        if content is None:
            path.unlink(missing_ok=True)
        else:
            self._atomic_write(path, content, mode=mode, kind=kind)

    def _load_registry(self) -> Registry:
        try:
            return parse_registry_text(self.registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise AdminError(f"mPulse registry does not exist: {self.registry_path}") from exc
        except RegistryError as exc:
            raise AdminError(str(exc)) from exc

    def _load_registry_optional(self) -> Optional[Registry]:
        try:
            return parse_registry_text(self.registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except RegistryError as exc:
            raise AdminError(str(exc)) from exc

    def _registry_checksum(self, registry: Registry) -> str:
        return hashlib.sha256(registry.canonical_json().encode("utf-8")).hexdigest()

    def _record(self, event: dict[str, Any]) -> None:
        safe_event = {**event, "timestamp": self.clock()}
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with self.history_path.open("a", encoding="utf-8") as history_file:
            history_file.write(json.dumps(safe_event, sort_keys=True) + "\n")
            history_file.flush()
            os.fsync(history_file.fileno())
        os.chmod(self.history_path, 0o640)
        self.apply_ownership(self.history_path, "state")
        self.audit(safe_event)

    def _backup_registry(self) -> Optional[Path]:
        if not self.registry_path.exists():
            return None
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        backup_path = self.backups_dir / f"mpulse-profiles-{self.clock()}.json"
        self._atomic_write(backup_path, self.registry_path.read_bytes(), mode=0o640, kind="state")
        return backup_path

    def _rotate_backups(self) -> None:
        backups = sorted(self.backups_dir.glob("mpulse-profiles-*.json"))
        for stale in backups[: max(0, len(backups) - self.backup_limit)]:
            stale.unlink()

    def _probe_all(self, profiles: Sequence[Profile]) -> None:
        for profile in profiles:
            self.probe(profile)

    def _event(
        self,
        *,
        action: str,
        actor: str,
        old_registry: Optional[Registry],
        new_registry: Registry,
    ) -> dict[str, Any]:
        return {
            "action": action,
            "actor": actor,
            "endpoint_hosts": sorted(
                urlsplit(profile.script_base_url).hostname or "" for profile in new_registry.enabled_profiles
            ),
            "new_enabled": [profile.name for profile in new_registry.enabled_profiles],
            "new_primary": new_registry.primary,
            "old_enabled": (
                [profile.name for profile in old_registry.enabled_profiles] if old_registry is not None else []
            ),
            "old_primary": old_registry.primary if old_registry is not None else None,
            "registry_checksum": self._registry_checksum(new_registry),
        }

    def _transition_locked(
        self,
        registry: Registry,
        *,
        actor: str,
        action: str,
        probes: Sequence[Profile],
        old_registry: Optional[Registry] = None,
    ) -> bool:
        if old_registry is None:
            try:
                old_registry = self._load_registry_optional()
            except AdminError:
                old_registry = None
        if old_registry is not None and old_registry.canonical_json() == registry.canonical_json():
            self.verify(registry)
            return False

        self._probe_all(probes)
        old_registry_bytes = self._read_optional(self.registry_path)
        old_config = self._read_optional(self.browser_config_path)
        backup_path = self._backup_registry()
        self._atomic_write(
            self.registry_path,
            registry.canonical_json().encode("utf-8"),
            mode=0o640,
            kind="registry",
        )
        self._atomic_write(
            self.browser_config_path,
            render_browser_config(registry).encode("utf-8"),
            mode=0o640,
            kind="public",
        )
        event = self._event(
            action=action,
            actor=actor,
            old_registry=old_registry,
            new_registry=registry,
        )
        try:
            self.verify(registry)
        except Exception as exc:
            self._restore_optional(self.registry_path, old_registry_bytes, mode=0o640, kind="registry")
            self._restore_optional(self.browser_config_path, old_config, mode=0o640, kind="public")
            if backup_path is not None:
                backup_path.unlink(missing_ok=True)
            self._record({**event, "outcome": "rolled-back"})
            if isinstance(exc, AdminError):
                raise
            raise AdminError(f"Profile verification failed: {exc}") from exc
        self._rotate_backups()
        self._record({**event, "outcome": "success"})
        return True

    def install_registry(self, text: str, *, actor: str) -> None:
        try:
            registry = parse_registry_text(text)
        except RegistryError as exc:
            raise AdminError(str(exc)) from exc
        with self._mutation_lock():
            self._transition_locked(
                registry,
                actor=actor,
                action="install-registry",
                probes=registry.enabled_profiles,
            )

    def enable(self, name: str, *, actor: str) -> None:
        with self._mutation_lock():
            registry = self._load_registry()
            try:
                candidate = registry.with_enabled(name, True)
            except RegistryError as exc:
                raise AdminError(str(exc)) from exc
            self._transition_locked(
                candidate,
                actor=actor,
                action="enable",
                probes=(candidate.profile(name),) if candidate is not registry else (),
                old_registry=registry,
            )

    def disable(self, name: str, *, actor: str) -> None:
        with self._mutation_lock():
            registry = self._load_registry()
            try:
                candidate = registry.with_enabled(name, False)
            except RegistryError as exc:
                raise AdminError(str(exc)) from exc
            self._transition_locked(
                candidate,
                actor=actor,
                action="disable",
                probes=(),
                old_registry=registry,
            )

    def set_primary(self, name: str, *, actor: str) -> None:
        with self._mutation_lock():
            registry = self._load_registry()
            try:
                candidate = registry.with_primary(name)
            except RegistryError as exc:
                raise AdminError(str(exc)) from exc
            self._transition_locked(
                candidate,
                actor=actor,
                action="primary",
                probes=(candidate.profile(name),) if candidate is not registry else (),
                old_registry=registry,
            )

    def publish(self, *, actor: str) -> None:
        with self._mutation_lock():
            registry = self._load_registry()
            self._probe_all(registry.enabled_profiles)
            old_config = self._read_optional(self.browser_config_path)
            self._atomic_write(
                self.browser_config_path,
                render_browser_config(registry).encode("utf-8"),
                mode=0o640,
                kind="public",
            )
            event = self._event(
                action="publish",
                actor=actor,
                old_registry=registry,
                new_registry=registry,
            )
            try:
                self.verify(registry)
            except Exception as exc:
                self._restore_optional(self.browser_config_path, old_config, mode=0o640, kind="public")
                self._record({**event, "outcome": "rolled-back"})
                if isinstance(exc, AdminError):
                    raise
                raise AdminError(f"Profile verification failed: {exc}") from exc
            self._record({**event, "outcome": "success"})

    def migrate_v1(self, *, actor: str) -> None:
        with self._mutation_lock():
            try:
                active = self.active_path.read_text(encoding="utf-8").strip()
                legacy_text = self.registry_path.read_text(encoding="utf-8")
            except FileNotFoundError as exc:
                raise AdminError("Legacy registry migration requires an active profile and registry") from exc
            if not active:
                raise AdminError("Legacy registry migration requires an active profile")
            try:
                registry = migrate_v1_registry_text(legacy_text, primary=active)
            except RegistryError as exc:
                raise AdminError(str(exc)) from exc
            self._transition_locked(
                registry,
                actor=actor,
                action="migrate-v1",
                probes=registry.enabled_profiles,
                old_registry=None,
            )
            self.active_path.unlink(missing_ok=True)
            self.previous_path.unlink(missing_ok=True)

    def rollback(self, *, actor: str) -> None:
        with self._mutation_lock():
            current = self._load_registry()
            candidate = None
            for backup in sorted(self.backups_dir.glob("mpulse-profiles-*.json"), reverse=True):
                try:
                    possible = parse_registry_text(backup.read_text(encoding="utf-8"))
                except (OSError, RegistryError):
                    continue
                if possible.canonical_json() != current.canonical_json():
                    candidate = possible
                    break
            if candidate is None:
                raise AdminError("No previous valid registry snapshot is available for rollback")
            self._transition_locked(
                candidate,
                actor=actor,
                action="rollback",
                probes=candidate.enabled_profiles,
                old_registry=current,
            )


def _load_public_base_url(path: Path) -> str:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        value = payload["public_base_url"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise AdminError(f"Invalid mPulse administrator configuration: {path}") from exc
    if not isinstance(value, str) or not value.startswith("https://"):
        raise AdminError("Administrator public_base_url must use HTTPS")
    return value


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("install-registry")
    for command in ("enable", "disable", "primary"):
        command_parser = subparsers.add_parser(command)
        command_parser.add_argument("profile")
    subparsers.add_parser("publish")
    subparsers.add_parser("migrate-v1")
    subparsers.add_parser("rollback")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        public_base_url = _load_public_base_url(DEFAULT_ADMIN_CONFIG_PATH)
        admin = MPulseAdmin(
            probe=make_profile_probe(public_base_url),
            verify=make_public_verifier(public_base_url),
        )
        actor = os.environ.get("SUDO_USER") or os.environ.get("USER") or "unknown"
        if args.command == "install-registry":
            admin.install_registry(sys.stdin.read(), actor=actor)
        elif args.command == "enable":
            admin.enable(args.profile, actor=actor)
        elif args.command == "disable":
            admin.disable(args.profile, actor=actor)
        elif args.command == "primary":
            admin.set_primary(args.profile, actor=actor)
        elif args.command == "publish":
            admin.publish(actor=actor)
        elif args.command == "migrate-v1":
            admin.migrate_v1(actor=actor)
        else:
            admin.rollback(actor=actor)
    except (AdminError, RegistryError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
