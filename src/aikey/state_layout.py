"""Resolve flat or split device-profile state locations.

A profile directory holds ``config.json``. Legacy and synthetic profiles keep
runtime state files beside it; live container deployments may keep runtime
state under the ``runtime.state_dir`` subdirectory (for example ``state/``).
External read-only secrets are allowed only below an explicit root.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# Container mounts that hold separately provisioned read-only credentials.
EXTERNAL_REFERENCE_ROOTS = (PurePosixPath("/private"),)
_STATE_MARKERS = ("device-state.json", "identity.json", "device.crt", "device.key")


def is_external_reference(reference, roots=None) -> bool:
    path = PurePosixPath(str(reference))
    if not path.is_absolute():
        return False
    for root in EXTERNAL_REFERENCE_ROOTS if roots is None else roots:
        candidate = PurePosixPath(str(root))
        if path == candidate or candidate in path.parents:
            return True
    return False


def state_prefix_for(directory: Path, runtime) -> str:
    """Return the runtime-subdir name when the profile uses a split layout."""
    directory = Path(directory)
    if not isinstance(runtime, str) or not runtime:
        return ""
    name = PurePosixPath(runtime).name
    if name in {"", ".", ".."}:
        return ""
    try:
        candidate = directory / name
        if not candidate.is_dir() or candidate.is_symlink():
            return ""
        root_markers = any((directory / marker).exists() or (directory / marker).is_symlink()
                           for marker in _STATE_MARKERS)
        sub_markers = any((candidate / marker).exists() or (candidate / marker).is_symlink()
                          for marker in _STATE_MARKERS)
        if sub_markers or not root_markers:
            return name
    except OSError:
        return ""
    return ""


@dataclass(frozen=True)
class ProfileLayout:
    profile_dir: Path
    state_dir: Path
    runtime: str | None
    state_prefix: str

    @property
    def config_path(self) -> Path:
        return self.profile_dir / "config.json"

    def state_path(self, name: str) -> Path:
        return self.state_dir.joinpath(*PurePosixPath(name).parts)

    def state_archive_name(self, name: str) -> str:
        clean = PurePosixPath(name).as_posix()
        return f"{self.state_prefix}/{clean}" if self.state_prefix else clean

    @property
    def profile_root_container(self) -> PurePosixPath | None:
        if not self.runtime or not self.state_prefix:
            return None
        runtime = PurePosixPath(self.runtime)
        if runtime.name != self.state_prefix:
            return None
        return runtime.parent

    def resolve_reference(self, reference):
        """Classify a config file reference.

        Returns ``(kind, value)`` with kind ``local``, ``external``,
        ``unsupported``, or ``None``. Local values are host ``Path`` objects;
        relative references stay relative to the profile directory.
        """
        if not isinstance(reference, str) or not reference:
            return None, None
        posix = PurePosixPath(reference)
        if not posix.is_absolute():
            return "local", self.profile_dir.joinpath(*posix.parts)
        if self.runtime:
            runtime = PurePosixPath(self.runtime)
            if posix == runtime or runtime in posix.parents:
                relative = posix.relative_to(runtime)
                return "local", self.state_dir.joinpath(*relative.parts)
        root = self.profile_root_container
        if root is not None and (posix == root or root in posix.parents):
            relative = posix.relative_to(root)
            return "local", self.profile_dir.joinpath(*relative.parts)
        if is_external_reference(posix):
            return "external", Path(reference)
        return "unsupported", Path(reference)


def resolve_layout(directory: Path, config: dict, *, kind: str = "aikey") -> ProfileLayout:
    directory = Path(directory)
    if kind != "aikey":
        return ProfileLayout(directory, directory, "/state", "")
    runtime = (config.get("runtime") or {}).get("state_dir")
    runtime = runtime if isinstance(runtime, str) and runtime else None
    prefix = state_prefix_for(directory, runtime)
    state_dir = directory / prefix if prefix else directory
    return ProfileLayout(directory, state_dir, runtime, prefix)


def archive_state_prefix(config: dict, kind: str, names) -> str:
    """Infer the state subdirectory prefix of an archive from its file names."""
    if kind != "aikey":
        return ""
    files = {str(name) for name in names}
    candidates = set()
    for name in files:
        path = PurePosixPath(name)
        if path.name in {"device.crt", "device.key", "device-state.json", "identity.json"}:
            parent = path.parent.as_posix()
            candidates.add("" if parent == "." else parent)
    runtime = (config.get("runtime") or {}).get("state_dir")
    runtime_name = PurePosixPath(runtime).name if isinstance(runtime, str) and runtime else ""
    if runtime_name in candidates:
        return runtime_name
    if "" in candidates:
        return ""
    if len(candidates) == 1:
        return next(iter(candidates))
    return runtime_name


def archive_reference_name(config: dict, kind: str, prefix: str, reference):
    """Resolve a config reference to an archive-relative name or external mark."""
    if not isinstance(reference, str) or not reference:
        return None, None
    posix = PurePosixPath(reference)
    runtime = (config.get("runtime") or {}).get("state_dir") if kind == "aikey" else "/state"
    runtime = runtime if isinstance(runtime, str) and runtime else None
    if not posix.is_absolute():
        return "profile", posix.as_posix()
    if runtime:
        rt = PurePosixPath(runtime)
        if posix == rt or rt in posix.parents:
            relative = posix.relative_to(rt).as_posix()
            return "profile", f"{prefix}/{relative}" if prefix else relative
    if kind == "aikey" and runtime and prefix:
        rt = PurePosixPath(runtime)
        if rt.name == prefix:
            root = rt.parent
            if posix == root or root in posix.parents:
                return "profile", posix.relative_to(root).as_posix()
    if is_external_reference(posix):
        return "external", posix.as_posix()
    return "unsupported", posix.as_posix()
