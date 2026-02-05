"""Centralized logging configuration for Sortsy."""

import logging
import sys
from pathlib import Path

_CONFIGURED = False


def setup_logging(verbose: bool = False, quiet: bool = False, log_file: Path | None = None) -> logging.Logger:
    """Configure and return the root Sortsy logger.

    Args:
        verbose: Enable DEBUG-level output to console.
        quiet: Suppress all console output except errors.
        log_file: Optional path to a log file.
    """
    global _CONFIGURED

    logger = logging.getLogger("sortsy")

    if _CONFIGURED:
        return logger

    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    # Console handler
    console = logging.StreamHandler(sys.stderr)
    if quiet:
        console.setLevel(logging.ERROR)
    elif verbose:
        console.setLevel(logging.DEBUG)
    else:
        console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter("%(levelname)-8s %(message)s"))
    logger.addHandler(console)

    # File handler
    if log_file:
        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s")
        )
        logger.addHandler(fh)

    _CONFIGURED = True
    return logger


def get_logger(name: str = "sortsy") -> logging.Logger:
    """Return a child logger under the sortsy namespace."""
    return logging.getLogger(f"sortsy.{name}")
