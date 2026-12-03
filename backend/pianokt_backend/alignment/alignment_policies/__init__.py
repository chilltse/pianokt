"""Canonical alignment, independent of alignment and KC policies."""
import json
from importlib.resources import files

DEFAULT_ALIGNMENT_VERSION = "2.0.0"


def resolve_alignment_version(version=None):
    version = DEFAULT_ALIGNMENT_VERSION if version is None else version
    if version not in ("2.0.0", "2.1.0", "2.2.0"):
        raise ValueError(f"Unsupported alignment version: {version}")
    return version


def load_alignment_policy(version=None):
    version = resolve_alignment_version(version)
    return json.loads(files(__package__).joinpath("versions", "v" + version.replace(".", "_") + ".json").read_text())

