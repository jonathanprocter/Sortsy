"""Configuration loading and validation for Sortsy."""

import copy
from pathlib import Path
from typing import Any

from logger_setup import get_logger

log = get_logger("config")

DEFAULTS: dict[str, Any] = {
    "sources": ["~/Downloads"],
    "destination": "~/Sorted",
    "analysis_depth": "standard",
    "duplicate_strategy": "move_to_duplicates",
    "max_depth": 5,
    "dry_run": False,
    "follow_symlinks": False,
    "exclude_patterns": [
        ".*",           # hidden files/dirs
        "__pycache__",
        "node_modules",
        ".git",
        ".DS_Store",
        "Thumbs.db",
    ],
    "category_folders": {
        "Documents": "Documents",
        "Images": "Images",
        "Videos": "Videos",
        "Audio": "Audio",
        "Archives": "Archives",
        "Code": "Code",
        "Data": "Data",
        "Fonts": "Fonts",
        "Executables": "Executables",
        "Other": "Other",
    },
    "naming_template": "{original}",
    "date_format": "%Y-%m-%d",
    "organize_by": "category",  # category | extension | date | custom
    "type_overrides": {},
    "min_file_size": 0,
    "max_file_size": 0,  # 0 = unlimited
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning a new dict."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _expand_paths(config: dict) -> dict:
    """Expand ~ and resolve paths in known path fields."""
    if "sources" in config:
        config["sources"] = [
            str(Path(s).expanduser().resolve()) for s in config["sources"]
        ]
    if "destination" in config:
        config["destination"] = str(
            Path(config["destination"]).expanduser().resolve()
        )
    return config


def _validate(config: dict) -> list[str]:
    """Return a list of validation warnings (non-fatal)."""
    warnings = []
    valid_depths = {"none", "basic", "standard", "deep"}
    if config.get("analysis_depth") not in valid_depths:
        warnings.append(
            f"Invalid analysis_depth '{config.get('analysis_depth')}'; "
            f"falling back to 'standard'"
        )
        config["analysis_depth"] = "standard"

    valid_strategies = {"skip", "rename", "delete_oldest", "delete_newest",
                        "move_to_duplicates", "ask"}
    if config.get("duplicate_strategy") not in valid_strategies:
        warnings.append(
            f"Invalid duplicate_strategy '{config.get('duplicate_strategy')}'; "
            f"falling back to 'move_to_duplicates'"
        )
        config["duplicate_strategy"] = "move_to_duplicates"

    valid_organize = {"category", "extension", "date", "custom"}
    if config.get("organize_by") not in valid_organize:
        warnings.append(
            f"Invalid organize_by '{config.get('organize_by')}'; "
            f"falling back to 'category'"
        )
        config["organize_by"] = "category"

    return warnings


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load configuration from YAML, merge with defaults, validate, expand paths.

    Args:
        config_path: Path to a YAML config file. If None, tries ./user_config.yaml
                     then ~/.sortsy/config.yaml, falling back to defaults only.
    """
    user_config: dict[str, Any] = {}

    # Locate config file
    candidates = []
    if config_path:
        candidates.append(Path(config_path))
    else:
        candidates.append(Path("user_config.yaml"))
        candidates.append(Path.home() / ".sortsy" / "config.yaml")

    for path in candidates:
        path = path.expanduser().resolve()
        if path.is_file():
            log.debug("Loading config from %s", path)
            try:
                import yaml
                with open(path, "r") as f:
                    user_config = yaml.safe_load(f) or {}
                log.info("Configuration loaded from %s", path)
            except ImportError:
                log.warning("PyYAML not installed; using default configuration")
            except Exception as exc:
                log.warning("Failed to parse %s: %s; using defaults", path, exc)
            break
    else:
        log.debug("No config file found; using defaults")

    # Merge and validate
    config = _deep_merge(DEFAULTS, user_config)
    warnings = _validate(config)
    for w in warnings:
        log.warning(w)
    config = _expand_paths(config)

    return config
