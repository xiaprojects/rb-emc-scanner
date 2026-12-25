# This file is part of RB.
#
# Copyright (C) 2026 XIAPROJECTS SRL
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""Configuration loading and validation.

Every default is in the shipped `data/config.json`. A user file holds only what differs: it
is laid over the defaults. The schema refuses unknown keys, so a mistyped key is an error
and not a setting silently ignored.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["ConfigError", "load", "SCHEMA_PATH", "SHIPPED_PATH", "USER_PATH"]

_DATA = Path(__file__).resolve().parent / "data"
SCHEMA_PATH = _DATA / "config.schema.json"
SHIPPED_PATH = _DATA / "config.json"
USER_PATH = Path("~/.config/rbemc/config.json")


class ConfigError(ValueError):
    """Any invalid configuration. Always names the offending path."""


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"cannot read {path}: {e.strerror}") from e
    except ValueError as e:
        raise ConfigError(f"{path}: invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be an object")
    return data


def validate(data: dict) -> None:
    import jsonschema
    validator = jsonschema.Draft202012Validator(_read(SCHEMA_PATH))
    errors = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.path)))
    if errors:
        e = errors[0]
        path = "".join(f"[{p!r}]" for p in e.path)
        more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
        raise ConfigError(f"config{path}: {e.message}{more}")
    previous = 0.0
    for lo, hi in data["scan"]["ranges_mhz"]:
        if lo < previous or hi - lo < 3:
            raise ConfigError("config['scan']['ranges_mhz']: ranges must be in order, must not "
                              "overlap, and must be at least 3 MHz wide")
        previous = hi


def load(path: str | Path | None = None) -> dict:
    """The shipped defaults with the user's file over them. Raises `ConfigError`."""
    data = _read(SHIPPED_PATH)
    user = Path(path) if path is not None else USER_PATH.expanduser()
    if path is not None or user.exists():
        for key, value in _read(user).items():
            if isinstance(value, dict) and isinstance(data.get(key), dict):
                data[key].update(value)
            else:
                data[key] = value
    validate(data)
    return data
