"""Logging setup. Nothing fancy."""

import logging
import sys
from pathlib import Path

_configured = set()


def setup(name, level="INFO"):
    """Get a logger. Idempotent per name."""
    lg = logging.getLogger(name)
    if name in _configured:
        return lg

    lg.setLevel(getattr(logging, level.upper(), logging.INFO))

    fmt = logging.Formatter(
        "[%(asctime)s] %(name)s %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    lg.addHandler(sh)

    # file handler - best effort
    log_dir = Path("logs")
    try:
        log_dir.mkdir(exist_ok=True)
        fh = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
        fh.setFormatter(fmt)
        lg.addHandler(fh)
    except OSError:
        pass

    _configured.add(name)
    return lg
