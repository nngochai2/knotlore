"""The error a tool raises for a failure its caller should see."""

from __future__ import annotations


class ToolFailure(Exception):
    """A tool call that failed in a way the caller should see. The server
    returns it as an MCP error result (`isError`)."""
