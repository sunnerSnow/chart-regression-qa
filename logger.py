"""
logger.py — Colored logging for Chart Regression QA Platform.
"""

import logging
import sys

from config import config

try:
    import colorlog
    _HAS_COLORLOG = True
except ImportError:
    _HAS_COLORLOG = False


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, config.log_level.upper(), logging.INFO))

    # Console handler
    if _HAS_COLORLOG:
        fmt = "%(log_color)s%(asctime)s [%(levelname)s] %(name)s%(reset)s — %(message)s"
        handler = colorlog.StreamHandler(sys.stdout)
        handler.setFormatter(colorlog.ColoredFormatter(fmt, datefmt="%Y-%m-%d %H:%M:%S"))
    else:
        fmt = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S"))

    logger.addHandler(handler)

    # File handler
    if config.log_file:
        fh = logging.FileHandler(config.log_file, encoding="utf-8")
        fh.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s — %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
        logger.addHandler(fh)

    return logger
