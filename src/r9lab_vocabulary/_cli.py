"""Output handling for the proposal checkers."""

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from _typeshed import SupportsWrite


class ProposalParser(argparse.ArgumentParser):
    def print_help(self, file: SupportsWrite[str] | None = None) -> None:
        if file is not None and file is not sys.stdout:
            super().print_help(file)
        elif status := write_result(self.format_help()):
            self.exit(status)


def write_result(result: str) -> int:
    """Write and flush a result so I/O errors reach the caller as exit 3."""
    if sys.stdout is None:
        sys.stderr.write("error: could not write results: stdout is closed\n")
        return 3
    try:
        sys.stdout.write(result)
        sys.stdout.flush()
    except OSError as error:
        # Prevent Python's shutdown flush from retrying the failed write and returning 120.
        with Path(os.devnull).open("wb") as discard:
            os.dup2(discard.fileno(), sys.stdout.fileno())
        if not isinstance(error, BrokenPipeError):
            sys.stderr.write(f"error: could not write results: {error}\n")
        return 3
    return 0
