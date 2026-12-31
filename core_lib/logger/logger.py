"""Standardized ANSI-colored terminal logger for core-services and automation scripts."""

from __future__ import annotations

import sys
from datetime import datetime
from typing import Final


class Logger:
    """
    Standardized ANSI-colored logger for automation pipelines.
    Provides clean, professional terminal output without file persistence.
    """

    # ANSI Escape Sequences for Terminal Formatting
    _HEADER: Final[str] = "\033[95m"
    _GREEN: Final[str] = "\033[92m"
    _WARNING: Final[str] = "\033[93m"
    _FAIL: Final[str] = "\033[91m"
    _ENDC: Final[str] = "\033[0m"
    _BOLD: Final[str] = "\033[1m"

    def __init__(self) -> None:
        self._colors_enabled: bool = sys.stdout.isatty()

    @staticmethod
    def _get_timestamp() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _c(self, code: str) -> str:
        return code if self._colors_enabled else ""

    def info(self, message: str) -> None:
        """Log an informational message to stdout."""
        print(f"[INFO {self._get_timestamp()}] {message}")

    def success(self, message: str) -> None:
        """Log a success message in green to stdout."""
        g, end = self._c(self._GREEN), self._c(self._ENDC)
        print(f"[{g}SUCCESS {self._get_timestamp()}]{end} {message}")

    def warning(self, message: str) -> None:
        """Log a warning message in yellow to stdout."""
        y, end = self._c(self._WARNING), self._c(self._ENDC)
        print(f"[{y}WARNING {self._get_timestamp()}]{end} {message}")

    def error(self, message: str, exception: Exception | None = None) -> None:
        """Log an error message (with optional exception summary) to stderr."""
        error_msg: str = f"{message} | Error: {exception}" if exception else message
        r, end = self._c(self._FAIL), self._c(self._ENDC)
        print(f"[{r}ERROR {self._get_timestamp()}]{end} {error_msg}", file=sys.stderr)

    def exception(self, message: str, exception: Exception | None = None) -> None:
        """Log an error message and optional exception summary to stderr (no traceback)."""
        self.error(message=message, exception=exception)

    def section(self, title: str) -> None:
        """Log an uppercase bold section header to stdout."""
        b, h, end = self._c(self._BOLD), self._c(self._HEADER), self._c(self._ENDC)
        print(f"[{self._get_timestamp()}] {b}{h}{title.upper()}{end}")

    def subsection(self, message: str) -> None:
        """Log a bold subsection header to stdout."""
        b, end = self._c(self._BOLD), self._c(self._ENDC)
        print(f"[{self._get_timestamp()}] {b}{message}{end}")

    def print(self, message: str, color: str | None = None) -> None:
        """Print a raw message to stdout with an optional ANSI color prefix."""
        c: str = self._c(color) if color else ""
        end: str = self._c(self._ENDC) if color else ""
        print(f"{c}{message}{end}")


logger: Logger = Logger()


def get_logger() -> Logger:
    """Return the default singleton Logger instance."""
    return logger
