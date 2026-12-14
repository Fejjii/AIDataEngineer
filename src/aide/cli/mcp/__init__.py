"""Read-only MCP server for Claude Code, Codex and other MCP clients."""

from aide.cli.mcp.server import TOOL_NAMES, McpServer
from aide.cli.mcp.transports import create_mcp_http_app, serve_stdio

__all__ = ["TOOL_NAMES", "McpServer", "create_mcp_http_app", "serve_stdio"]
