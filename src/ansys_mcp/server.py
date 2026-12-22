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
                        "description": "Session mode: 'grpc' (default, localhost gRPC server) or 'embedded' (experimental in-process PyMechanical App; see README §2(l) caution and threading note)",
                    },
                    "version": {"type": "integer", "description": "Ansys version code, e.g. 261 for 2026 R1"},
                    "port": {"type": "integer", "description": "Optional gRPC port (mode='grpc' only)"},
                    "show_gui": {"type": "boolean", "default": False, "description": "Show Mechanical GUI window (mode='grpc' only)"},
                    "db_file": {"type": "string", "description": "Optional .mechdb path to open on launch (mode='embedded' only)"},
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
            name="import_geometry",
            description="Import a CAD assembly or part (.agdb, .step, .stp, .scdoc, .scdocx, etc.) into Mechanical",
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Path to CAD file"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": ["file_path"],
            },
        ),
        types.Tool(
            name="create_automatic_contacts",
            description="Auto-detect contact pairs across bodies in the active Mechanical model",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="set_contact_type",
            description="Change a named Contact Region's ContactType (e.g. Bonded, Frictional, Frictionless, NoSeparation, Rough) and optional friction coefficient",
            inputSchema={
                "type": "object",
                "properties": {
                    "contact_name": {"type": "string", "description": "Exact Contact Region name"},
                    "contact_type": {
                        "type": "string",
                        "enum": ["Bonded", "NoSeparation", "Frictionless", "Rough", "Frictional"],
                        "description": "Ansys ContactType enum value",
                    },
                    "friction_coeff": {"type": "number", "description": "Optional friction coefficient (for Frictional contacts)"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": ["contact_name", "contact_type"],
            },
        ),
        types.Tool(
            name="generate_mesh",
            description="Generate the Mechanical FE mesh with an optional explicit unit-tagged element size (e.g. '5 [mm]')",
            inputSchema={
                "type": "object",
                "properties": {
                    "element_size": {"type": "string", "description": "Optional explicit Quantity string with units, e.g. '5 [mm]'"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="add_fixed_support",
            description="Attach a Fixed Support using a Named Selection, explicit face IDs, or a face area filter",
            inputSchema={
                "type": "object",
                "properties": {
                    "analysis_name": {"type": "string", "description": "Target analysis name (defaults to first analysis, or creates Modal)"},
                    "named_selection": {"type": "string", "description": "Exact Named Selection name"},
                    "face_ids": {"type": "array", "items": {"type": "integer"}, "description": "Explicit geometry entity IDs"},
                    "face_area_filter": {
                        "type": "object",
                        "properties": {
                            "target_area": {"type": "number"},
                            "tolerance": {"type": "number", "default": 0.01},
                            "body_index": {"type": "integer", "default": 0},
                        },
                        "required": ["target_area"],
                        "description": "Match faces on a body within tolerance of target_area",
                    },
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="run_modal_analysis",
            description="Create or reuse a Modal analysis (optionally pre-stressed from a Static Structural analysis), solve, and return natural frequencies",
            inputSchema={
                "type": "object",
                "properties": {
                    "num_modes": {"type": "integer", "default": 6, "description": "Number of modes to extract"},
                    "analysis_name": {"type": "string", "description": "Existing Modal analysis name to reuse"},
                    "prestress_analysis_name": {"type": "string", "description": "Optional Static Structural analysis name for Pre-stressed Modal"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": [],
            },
        ),
        types.Tool(
            name="save_project",
            description="Save the active Mechanical database to a native .mechdb file",
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Destination .mechdb file path"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": ["file_path"],
            },
        ),
        types.Tool(
            name="open_project",
            description="Open an existing native .mechdb file in an active Mechanical session",
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Path to existing .mechdb file"},
                    "session_id": {"type": "string", "description": "Target session ID (defaults to latest session)"},
                },
                "required": ["file_path"],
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
        elif name == "import_geometry":
            result = await manager.import_geometry(
                file_path=args["file_path"],
                session_id=args.get("session_id"),
            )
        elif name == "create_automatic_contacts":
            result = await manager.create_automatic_contacts(session_id=args.get("session_id"))
        elif name == "set_contact_type":
            result = await manager.set_contact_type(
                contact_name=args["contact_name"],
                contact_type=args["contact_type"],
                friction_coeff=args.get("friction_coeff"),
                session_id=args.get("session_id"),
            )
        elif name == "generate_mesh":
            result = await manager.generate_mesh(
                element_size=args.get("element_size"),
                session_id=args.get("session_id"),
            )
        elif name == "add_fixed_support":
            result = await manager.add_fixed_support(
                analysis_name=args.get("analysis_name"),
                named_selection=args.get("named_selection"),
                face_ids=args.get("face_ids"),
                face_area_filter=args.get("face_area_filter"),
                session_id=args.get("session_id"),
            )
        elif name == "run_modal_analysis":
            result = await manager.run_modal_analysis(
                num_modes=args.get("num_modes", 6),
                analysis_name=args.get("analysis_name"),
                prestress_analysis_name=args.get("prestress_analysis_name"),
                session_id=args.get("session_id"),
            )
        elif name == "save_project":
            result = await manager.save_project(
                file_path=args["file_path"],
                session_id=args.get("session_id"),
            )
        elif name == "open_project":
            result = await manager.open_project(
                file_path=args["file_path"],
                session_id=args.get("session_id"),
            )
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
