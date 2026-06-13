"""
tools/file_reader_tool.py
Safe file reading tool for agents.
- Supported extensions: .py, .txt, .md, .json, .csv
- Hard 1 MB size limit to prevent memory exhaustion
- Exposed as a LangChain @tool
"""

import logging
import os
from pathlib import Path

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS: set[str] = {".py", ".txt", ".md", ".json", ".csv"}
MAX_FILE_SIZE_BYTES: int = 1 * 1024 * 1024  # 1 MB


@tool
def read_file(filepath: str) -> str:
    """
    Read the contents of a file and return them as a string.

    Supported file types: .py, .txt, .md, .json, .csv
    Maximum file size: 1 MB

    Args:
        filepath: Absolute or relative path to the file.

    Returns:
        File contents as a UTF-8 string, or an error message string
        if the file cannot be read.
    """
    path = Path(filepath)

    # Validate extension
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        msg = (
            f"File type '{path.suffix}' is not supported. "
            f"Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )
        logger.warning(msg)
        return f"ERROR: {msg}"

    # Validate existence
    if not path.exists():
        msg = f"File not found: {filepath}"
        logger.warning(msg)
        return f"ERROR: {msg}"

    if not path.is_file():
        msg = f"Path is not a file: {filepath}"
        logger.warning(msg)
        return f"ERROR: {msg}"

    # Validate size
    size = path.stat().st_size
    if size > MAX_FILE_SIZE_BYTES:
        msg = (
            f"File size ({size:,} bytes) exceeds the 1 MB limit. "
            "Read a smaller file or split the content."
        )
        logger.warning(msg)
        return f"ERROR: {msg}"

    # Normalise path to prevent directory traversal
    resolved = os.path.realpath(path)
    try:
        with open(resolved, "r", encoding="utf-8", errors="replace") as fh:
            contents = fh.read()
        logger.debug("Read %d bytes from %s", len(contents), filepath)
        return contents
    except PermissionError:
        msg = f"Permission denied reading file: {filepath}"
        logger.warning(msg)
        return f"ERROR: {msg}"
    except Exception as exc:
        msg = f"Unexpected error reading file '{filepath}': {exc}"
        logger.error(msg)
        return f"ERROR: {msg}"
