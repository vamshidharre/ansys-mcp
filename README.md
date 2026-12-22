# ansys-mcp

Clean-room [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server for **Ansys Mechanical** via PyMechanical, built for structural dynamics, NVH, and auditable FEA automation.

## Architecture

```mermaid
flowchart TB
    CLIENT["MCP Client\n(Claude Desktop / Antigravity / etc.)"]
    CLIENT -- "stdio (JSON-RPC 2.0)" --> SRV["ansys_mcp.server\n17 tools | 2 resources"]
    SRV --> MGR["MechanicalManager\n(sessions.py)"]
    MGR --> SCRIPTS["Script Builders & Audit Warnings\n(scripts.py)"]
    MGR -- "asyncio.to_thread" --> GRPC["PyMechanical gRPC\n(launch_mechanical / connect_to_mechanical)"]
    MGR -- "single-thread executor" --> EMB["PyMechanical Embedded\n(pymech.App)"]
    GRPC --> MECH["Ansys Mechanical"]
    EMB --> MECH
```

### Design choices
- **Non-blocking event loop:** All blocking PyMechanical calls run off the asyncio loop. Module imports stay on the main thread to avoid Windows C-extension/DLL loader deadlocks, and `check_status` uses `importlib.util.find_spec` instead of importing PyMechanical.
- **Dual session modes:** Supports remote gRPC (`mode="grpc"`, default headless `batch=True`, live-verified on Ansys 2026 R1) and experimental in-process embedded `pymech.App` (`mode="embedded"`, temp-file JSON fallback; note: spawning `pymech.App` inside a background worker thread stalled on Windows 2026 R1 and needs main-thread hosting).
- **Auditable models:** `get_model_summary` reads bodies, mesh counts, contacts, analyses, boundary conditions, and solved results, and flags common modeling assumptions (unmeshed models, active `Bonded` contacts, rigid `Fixed Support`s, unconstrained modal runs).
- **Multimodal post-processing:** `export_contour_image` returns both JSON metadata (`TextContent`) and the base64 PNG plot (`ImageContent`).

## Installation

```bash
pip install -e ".[mechanical,dev]"
```

Requires Python 3.10+, a local Ansys Mechanical installation, and `ansys-mechanical-core`.

## Tools

| Tool | Description |
| :--- | :--- |
| `check_status` | Check `ansys.mechanical.core` availability, detected `ANSYS_ROOT`/`AWP_ROOT*`, working directory, and active session count |
| `create_session` | Launch Mechanical in `grpc` (default, headless batch) or `embedded` (`App`) mode (optional `version`, `port`, `show_gui`, `db_file`) |
| `connect_session` | Attach to an already-running Mechanical gRPC server (`port`, `ip`) |
| `list_sessions` | List active sessions (`session_id`, `mode`, `version`, `project_directory`) |
| `close_session` | Close a specific (or latest) session and drop stale handles even on exit error |
| `close_all_sessions` | Close all active sessions |
| `run_script` | Execute a Python/IronPython script in an active Mechanical session |
| `get_model_summary` | Read-only model tree audit with deterministic assumption warnings |
| `import_geometry` | Import CAD geometry (`.agdb`, `.step`, `.stp`, `.scdoc`, `.scdocx`, etc.) |
| `create_automatic_contacts` | Auto-detect contact pairs across bodies |
| `set_contact_type` | Change a named contact's `ContactType` and optional `FrictionCoefficient` |
| `generate_mesh` | Generate mesh with optional explicit unit-tagged `element_size` (e.g. `"5 [mm]"`) |
| `add_fixed_support` | Attach a `Fixed Support` via `named_selection`, `face_ids`, or `face_area_filter` |
| `run_modal_analysis` | Solve Modal (optionally linked to a Static Structural analysis via `prestress_analysis_name`) and return frequency table |
| `save_project` | Save active database to a native `.mechdb` file |
| `open_project` | Open an existing native `.mechdb` file |
| `export_contour_image` | Export active viewport or named result contour plot as PNG (`ImageContent`) |

## Resources

- `ansys-mcp://status` — installation & environment status JSON
- `ansys-mcp://sessions` — active session list JSON

## MCP Client Configuration

```json
{
  "mcpServers": {
    "ansys-mcp": {
      "command": "python",
      "args": ["-m", "ansys_mcp"],
      "env": {
        "ANSYS_ROOT": "D:\\Ansys\\ANSYS Inc\\ANSYS Student\\v261",
        "AWP_ROOT261": "D:\\Ansys\\ANSYS Inc\\ANSYS Student\\v261"
      }
    }
  }
}
```

## Development

```bash
pytest -v
```

## Disclaimer, Licensing & Terms of Use

> **Not legal advice.** Review your own executed software license agreement and organization policies before use.

- **Unofficial project:** This repository is an independent, unofficial project and is **not** affiliated with, sponsored by, or endorsed by ANSYS, Inc. or Synopsys, Inc. For the official Apache-2.0 MCP server from Ansys, see [`ansys/pymechanical-mcp`](https://github.com/ansys/pymechanical-mcp).
- **Trademarks:** Any and all ANSYS, Inc. brand, product, service and feature names, logos and slogans such as Ansys and Mechanical are registered trademarks or trademarks of ANSYS, Inc. or its subsidiaries in the United States or other countries. All other brand, product, service and feature names or trademarks are the property of their respective owners.
- **No Ansys software bundled:** This MIT-licensed package only calls the separately installed MIT-licensed `ansys-mechanical-core` (PyMechanical) client. Users must hold their own valid license for Ansys® Mechanical software.
- **Standard commercial license rules (WLA, Web Version July 29, 2021):** Use is limited to internal data processing and does not permit service-bureau, ASP, or third-party batch-processing use (§2(e)). Do not bundle/distribute Ansys SDKs or link/compile Ansys programs with third-party software without prior written permission (§2(k), §2(l)). Prefer `mode="grpc"` (default localhost gRPC) over experimental in-process `mode="embedded"`.
- **Academic & free Student downloads:** Per Ansys Academic Usage terms, free Student downloads may only be used for non-proprietary student instruction, projects, and demonstrations — **no** commercial work, consulting, or competitive analysis/benchmarking (and subject to site-radius rules). Published screenshots require `"Images used courtesy of ANSYS, Inc."`.
- **AI, cloud LLMs & Technology Previews:** The October 2026 *Ansys Technology Preview License Agreement* (§1(b), §1(f)) prohibits using Technology Preview outputs/content to train, prompt, contextualize, evaluate, or augment AI Systems (including LLMs) or using them in uncontrolled Agentic Systems. Do **not** run this tool against Technology Preview builds, and do not send proprietary or NDA-covered CAD/simulation data to third-party cloud LLMs without confirming your license agreement and AI-provider terms.

## License

MIT License — Copyright (c) 2026 Vamshidhar Reddy.
