"""MCP stdio server exposing Ansys Mechanical tools and resources."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, List, Union

import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions

from . import __version__
from .sessions import MechanicalManager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ansys-mcp")

manager = MechanicalManager()
server = Server("ansys-mcp")

ContentBlock = Union[types.TextContent, types.ImageContent, types.EmbeddedResource]


@server.list_resources()
async def handle_list_resources() -> list[types.Resource]:
    return [
        types.Resource(
            uri="ansys-mcp://status",
            name="Ansys Mechanical Status",
            description="PyMechanical availability, detected Ansys root, and working directory",
            mimeType="application/json",
        ),
        types.Resource(
            uri="ansys-mcp://sessions",
            name="Active Mechanical Sessions",
            description="Currently tracked gRPC and embedded Mechanical sessions",
            mimeType="application/json",
        ),
    ]


@server.read_resource()
async def handle_read_resource(uri: Any) -> str:
    uri_str = str(uri)
    if uri_str == "ansys-mcp://status":
        return json.dumps(manager.check_status(), indent=2)
    if uri_str == "ansys-mcp://sessions":
        return json.dumps(manager.list_sessions(), indent=2)
    raise ValueError(f"Unknown resource: {uri_str}")


@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="check_status",
            description="Check PyMechanical availability, Ansys root path, working directory, and active session count",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        types.Tool(
            name="create_session",
            description="Launch a new Ansys Mechanical session in gRPC mode (default, headless batch) or embedded App mode",
            inputSchema={
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["grpc", "embedded"],
                        "default": "grpc",
                        "description": "Session mode: 'grpc' (remote server) or 'embedded' (in-process PyMechanical App)",
                    },
                    "version": {
                        "type": "integer",
                        "description": "Ansys version code, e.g. 261 for 2026 R1",
                    },
                    "port": {
                        "type": "integer",
                        "description": "Optional gRPC port (mode='grpc' only)",
                    },
                    "show_gui": {
                        "type": "boolean",
                        "default": False,
                        "description": "Show Mechanical GUI window (mode='grpc' only)",
                    },
                    "db_file": {
                        "type": "string",
                        "description": "Optional .mechdb path to open on launch (mode='embedded' only)",
                    },
                },
                "required": [],
            },
        ),
        types.Tool(
            name="connect_session",
            description="Connect to an already-running Ansys Mechanical gRPC server",
            inputSchema={
                "type": "object",
                "properties": {
                    "port": {"type": "integer", "description": "gRPC port of the running Mechanical instance"},
                    "ip": {"type": "string", "default": "localhost", "description": "Host IP (default: localhost)"},
                },
                "required": ["port"],
            },
        ),
        types.Tool(
            name="list_sessions",
            description="List all active Mechanical sessions tracked by this server",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        types.Tool(
            name="close_session",
            description="Close a specific (or latest) Mechanical session and remove it from memory",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                    "force": {"type": "boolean", "default": False, "description": "Force-terminate gRPC Mechanical process"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="close_all_sessions",
            description="Close all active Mechanical sessions",
            inputSchema={
                "type": "object",
                "properties": {
                    "force": {"type": "boolean", "default": False, "description": "Force-terminate gRPC Mechanical processes"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="run_script",
            description="Execute a Python/IronPython script inside an active Mechanical session",
            inputSchema={
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "Python/IronPython script to execute in Mechanical"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": ["script"],
            },
        ),
        types.Tool(
            name="get_model_summary",
            description="Read-only Mechanical model audit (bodies, mesh counts, contacts, analyses, boundary conditions, results) with assumption warnings",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="export_contour_image",
            description="Export the active Mechanical viewport or a named result contour plot as PNG and return it as MCP ImageContent",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                    "result_name": {"type": "string", "description": "Exact Solution result name to activate before export"},
                    "output_path": {"type": "string", "description": "Destination PNG path (defaults to working_directory/contour_<n>.png)"},
                    "fit_camera": {"type": "boolean", "default": True, "description": "Fit camera to model before exporting"},
                    "return_image": {"type": "boolean", "default": True, "description": "Include base64 PNG ImageContent in response"},
                },
                "required": [],
            },
        ),
    ]


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict | None) -> List[ContentBlock]:
    args = arguments or {}
    try:
        if name == "check_status":
            result = manager.check_status()
        elif name == "create_session":
            result = await manager.create_session(
                mode=args.get("mode", "grpc"),
                version=args.get("version"),
                port=args.get("port"),
                show_gui=args.get("show_gui", False),
                db_file=args.get("db_file"),
            )
        elif name == "connect_session":
            result = await manager.connect_session(
                port=args["port"],
                ip=args.get("ip", "localhost"),
            )
        elif name == "list_sessions":
            result = manager.list_sessions()
        elif name == "close_session":
            result = await manager.close_session(
                session_id=args.get("session_id"),
                force=args.get("force", False),
            )
        elif name == "close_all_sessions":
            result = await manager.close_all_sessions(force=args.get("force", False))
        elif name == "run_script":
            result = await manager.run_script(
                script=args["script"],
                session_id=args.get("session_id"),
            )
        elif name == "get_model_summary":
            result = await manager.get_model_summary(session_id=args.get("session_id"))
        elif name == "export_contour_image":
            result = await manager.export_contour_image(
                session_id=args.get("session_id"),
                result_name=args.get("result_name"),
                output_path=args.get("output_path"),
                fit_camera=args.get("fit_camera", True),
                return_image=args.get("return_image", True),
            )
            image_b64 = result.pop("_image_base64", None)
            blocks: List[ContentBlock] = [types.TextContent(type="text", text=json.dumps(result, indent=2))]
            if image_b64:
                blocks.append(
                    types.ImageContent(
                        type="image",
                        data=image_b64,
                        mimeType=result.get("mime_type", "image/png"),
                    )
                )
            return blocks
        else:
            raise ValueError(f"Unknown tool: {name}")

        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]
    except Exception as exc:
        logger.error("Error in tool %s: %s", name, exc)
        return [types.TextContent(type="text", text=json.dumps({"status": "error", "message": str(exc)}, indent=2))]


async def run_server() -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="ansys-mcp",
                server_version=__version__,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def main() -> None:
    asyncio.run(run_server())
