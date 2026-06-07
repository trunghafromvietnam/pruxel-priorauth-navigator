"""Builds the MongoDB MCP toolset for ADK agents.

Launches the official MongoDB MCP server (`npx -y mongodb-mcp-server`) over stdio
and exposes its database tools to an ADK agent. Pass read_only=True wherever the
agent must not mutate data.

Windows notes:
- `npx` is a `.cmd` batch script, so it must be launched via `cmd /c`.
- The child process environment must keep PATH/SystemRoot, so we merge the full
  os.environ instead of passing only the connection string.
"""

import os
import sys

from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters


def mongodb_toolset(read_only: bool = True) -> McpToolset:
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not set. Add it to your .env file.")

    server_args = ["-y", "mongodb-mcp-server"]
    if read_only:
        server_args.append("--readOnly")

    if sys.platform == "win32":
        command, args = "cmd", ["/c", "npx", *server_args]
    else:
        command, args = "npx", server_args

    # Keep the full environment (PATH, SystemRoot, ...) so node/npx are found,
    # then add the MongoDB connection string the MCP server reads.
    env = {**os.environ, "MDB_MCP_CONNECTION_STRING": uri}

    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(command=command, args=args, env=env),
            timeout=60,  # first run downloads the server via npx; give it room
        )
    )