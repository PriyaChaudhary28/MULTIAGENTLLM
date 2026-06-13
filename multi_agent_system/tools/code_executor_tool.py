"""
tools/code_executor_tool.py
Sandboxed Python code execution via subprocess.
- Hard 30-second timeout
- Dangerous import/call detection before execution
- Returns stdout, stderr, and exit code
"""

import ast
import logging
import subprocess
import sys
import textwrap
from typing import Any

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Safety: patterns we refuse to execute
# ---------------------------------------------------------------------------

DANGEROUS_PATTERNS: list[str] = [
    "os.system",
    "os.popen",
    "subprocess.call",
    "subprocess.Popen",
    "subprocess.run",
    "subprocess.check_output",
    "__import__",
    "eval(",
    "exec(",
    "open(",           # file writes are blocked; reads done via file_reader_tool
    "importlib",
    "ctypes",
    "socket",
    "urllib",
    "requests",
    "httpx",
    "shutil.rmtree",
    "shutil.move",
]


def _is_code_safe(code: str) -> tuple[bool, str]:
    """
    Static safety check before execution.
    Returns (is_safe, reason).
    """
    for pattern in DANGEROUS_PATTERNS:
        if pattern in code:
            return False, f"Blocked dangerous pattern: '{pattern}'"

    # Try to parse as valid Python
    try:
        ast.parse(code)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}"

    return True, ""


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


@tool
def execute_code(code: str) -> dict[str, Any]:
    """
    Execute a Python code snippet in an isolated subprocess with a 30-second timeout.

    The code is checked for dangerous patterns before execution.

    Args:
        code: Valid Python source code to execute.

    Returns:
        Dict with keys: ``stdout`` (str), ``stderr`` (str), ``exit_code`` (int),
        ``timed_out`` (bool), ``blocked`` (bool), ``block_reason`` (str).
    """
    # Safety gate
    is_safe, reason = _is_code_safe(code)
    if not is_safe:
        logger.warning("Code execution blocked: %s", reason)
        return {
            "stdout": "",
            "stderr": reason,
            "exit_code": -1,
            "timed_out": False,
            "blocked": True,
            "block_reason": reason,
        }

    # Wrap code so we can capture print output reliably
    wrapped = textwrap.dedent(code)

    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", wrapped],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            # shell=False is mandatory — never set shell=True
            shell=False,
        )
        try:
            stdout_bytes, stderr_bytes = proc.communicate(timeout=30)
            return {
                "stdout": stdout_bytes.decode("utf-8", errors="replace"),
                "stderr": stderr_bytes.decode("utf-8", errors="replace"),
                "exit_code": proc.returncode,
                "timed_out": False,
                "blocked": False,
                "block_reason": "",
            }
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()  # Drain pipes after kill to avoid deadlock
            logger.warning("Code execution timed out after 30 seconds.")
            return {
                "stdout": "",
                "stderr": "Execution timed out after 30 seconds.",
                "exit_code": -1,
                "timed_out": True,
                "blocked": False,
                "block_reason": "",
            }
    except Exception as exc:
        logger.error("Unexpected error during code execution: %s", exc)
        return {
            "stdout": "",
            "stderr": str(exc),
            "exit_code": -1,
            "timed_out": False,
            "blocked": False,
            "block_reason": "",
        }
