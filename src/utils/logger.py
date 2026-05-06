"""
Session logger using Python logging + Rich for DrewLinq Mac Bridge.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import os
from datetime import datetime
from logging.handlers import RotatingFileHandler

from rich.console import Console
from rich.logging import RichHandler
from rich.theme import Theme

# Custom dark theme for Rich console output
_DARK_THEME = Theme({
    "logging.level.debug": "dim cyan",
    "logging.level.info": "green",
    "logging.level.warning": "yellow",
    "logging.level.error": "bold red",
    "logging.level.critical": "bold white on red",
    "repr.str": "green",
    "repr.number": "cyan",
})

_console = Console(theme=_DARK_THEME, highlight=True)


def setup_logger(
    level: str = "INFO",
    raw_packets: bool = False,
    log_dir: str = "logs",
) -> logging.Logger:
    """
    Set up the DrewLinq session logger.

    Args:
        level:       Logging level string (DEBUG, INFO, WARNING, ERROR, CRITICAL).
        raw_packets: If True, enable a separate raw.log for hex packet dumps.
        log_dir:     Directory to store log files. Created if not exists.

    Returns:
        Configured logging.Logger instance named "drewlinq".
    """
    # Ensure log directory exists
    os.makedirs(log_dir, exist_ok=True)

    logger = logging.getLogger("drewlinq")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Prevent duplicate handlers if called multiple times
    if logger.handlers:
        logger.handlers.clear()

    # --- Rich console handler ---
    rich_handler = RichHandler(
        console=_console,
        show_time=True,
        show_level=True,
        show_path=False,
        markup=True,
        rich_tracebacks=True,
        log_time_format="[%H:%M:%S]",
    )
    rich_handler.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.addHandler(rich_handler)

    # --- Rotating file handler (main session log) ---
    session_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_log_path = os.path.join(log_dir, f"session_{session_ts}.log")
    file_handler = RotatingFileHandler(
        session_log_path,
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    # --- Raw packet log (optional) ---
    if raw_packets:
        raw_log_path = os.path.join(log_dir, "raw.log")
        raw_handler = RotatingFileHandler(
            raw_log_path,
            maxBytes=50 * 1024 * 1024,  # 50 MB
            backupCount=3,
            encoding="utf-8",
        )
        raw_handler.setLevel(logging.DEBUG)
        raw_formatter = logging.Formatter(
            fmt="%(asctime)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S.%f",
        )
        raw_handler.setFormatter(raw_formatter)

        # Use a child logger so raw packet logs don't flood the main log
        raw_logger = logging.getLogger("drewlinq.raw")
        raw_logger.setLevel(logging.DEBUG)
        raw_logger.propagate = False
        if raw_logger.handlers:
            raw_logger.handlers.clear()
        raw_logger.addHandler(raw_handler)

        logger.debug(
            f"Raw packet logging enabled → [cyan]{raw_log_path}[/cyan]",
            extra={"markup": True},
        )

    logger.info(
        f"Logger initialised — level=[green]{level}[/green] log_dir=[cyan]{log_dir}[/cyan]",
        extra={"markup": True},
    )
    return logger


def log_packet(logger: logging.Logger, direction: str, data: bytes) -> None:
    """
    Log a raw packet as a hex string.

    Args:
        logger:    Logger instance (usually the "drewlinq" logger).
        direction: "TX" or "RX".
        data:      Raw packet bytes.
    """
    hex_str = data.hex(" ").upper()
    length = len(data)
    raw_logger = logging.getLogger("drewlinq.raw")
    message = f"{direction} [{length:4d}] {hex_str}"
    raw_logger.debug(message)
    logger.debug(f"[cyan]{direction}[/cyan] {length}B: {hex_str}", extra={"markup": True})
