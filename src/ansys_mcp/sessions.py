"""Ansys Mechanical session management supporting gRPC and embedded App modes."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, TypeVar

from .scripts import (
    build_add_fixed_support_script,
    build_audit_warnings,
    build_auto_contacts_script,
    build_export_image_script,
    build_generate_mesh_script,
    build_import_geometry_script,
    build_model_summary_script,
    build_open_project_script,
    build_run_modal_script,
    build_save_project_script,
    build_set_contact_type_script,
)

T = TypeVar("T")
SessionMode = Literal["grpc", "embedded"]


@dataclass
class MechanicalSession:
    session_id: str
    mode: SessionMode
    client: Any
    version: Optional[str] = None
    project_directory: Optional[str] = None


def detect_ansys_root() -> str:
    """Return ANSYS_ROOT if set, otherwise the highest AWP_ROOT* env var."""
    explicit = os.environ.get("ANSYS_ROOT", "")
    if explicit:
        return explicit
    for key in sorted(os.environ.keys(), reverse=True):
        if key.startswith("AWP_ROOT") and os.environ.get(key):
            return os.environ[key]
    return ""


def default_work_dir() -> Path:
    """Resolve the working directory without touching unrelated project folders."""
    env_dir = os.environ.get("ANSYS_WORK_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / "ansys_mcp_work"


class MechanicalManager:
    """Manages active Ansys Mechanical sessions without blocking the MCP event loop."""

    def __init__(self, work_dir: Optional[Path] = None) -> None:
        self.ansys_root = detect_ansys_root()
        self.working_directory = Path(work_dir) if work_dir is not None else default_work_dir()
        self.sessions: Dict[str, MechanicalSession] = {}
        self._counter = 0
        self._image_counter = 0
        self._embedded_executor: Optional[ThreadPoolExecutor] = None

    def _next_id(self) -> str:
        self._counter += 1
        return f"mech-{self._counter}"

    def _ensure_work_dir(self) -> Path:
        self.working_directory.mkdir(parents=True, exist_ok=True)
        return self.working_directory

    async def _run_embedded(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run embedded PyMechanical calls on one dedicated OS thread for CLR safety."""
        if self._embedded_executor is None:
            self._embedded_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pymech-embedded")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._embedded_executor, lambda: fn(*args, **kwargs))

    def _resolve(self, session_id: Optional[str]) -> Optional[MechanicalSession]:
        if not self.sessions:
            return None
        if session_id is not None:
            return self.sessions.get(session_id)
        return self.sessions[list(self.sessions.keys())[-1]]

    def _require_session(self, session_id: Optional[str]) -> Tuple[Optional[MechanicalSession], Optional[Dict[str, Any]]]:
        session = self._resolve(session_id)
        if session is not None:
            return session, None
        msg = (
            "No active Mechanical session. Call create_session or connect_session first."
            if not self.sessions
            else f"Mechanical session '{session_id}' not found."
        )
        return None, {"status": "error", "message": msg}

    def check_status(self) -> Dict[str, Any]:
        """Check PyMechanical availability via find_spec (avoids heavy C-extension imports)."""
        try:
            pymech_installed = importlib.util.find_spec("ansys.mechanical.core") is not None
        except (ImportError, ModuleNotFoundError, ValueError):
            pymech_installed = False

        return {
            "status": "available" if pymech_installed else "not_found",
            "pymechanical_installed": pymech_installed,
            "ansys_root": self.ansys_root,
            "working_directory": str(self.working_directory),
            "active_sessions": len(self.sessions),
        }

    def list_sessions(self) -> Dict[str, Any]:
        """Return metadata for all active Mechanical sessions."""
        items = [
            {
                "session_id": s.session_id,
                "mode": s.mode,
                "version": s.version,
                "project_directory": s.project_directory,
            }
            for s in self.sessions.values()
        ]
        return {"status": "success", "sessions": items, "total": len(items)}

    async def create_session(
        self,
        mode: SessionMode = "grpc",
        version: Optional[int] = None,
        port: Optional[int] = None,
        show_gui: bool = False,
        db_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Launch a new Mechanical session in gRPC (default) or embedded App mode."""
        if mode not in ("grpc", "embedded"):
            return {"status": "error", "message": f"Unsupported mode '{mode}'. Expected 'grpc' or 'embedded'."}

        try:
            # Import on the main thread to avoid Windows C-extension/DLL loader deadlocks.
            import ansys.mechanical.core as pymech
        except ImportError:
            return {"status": "error", "message": "PyMechanical (ansys-mechanical-core) is not installed."}

        try:
            if mode == "grpc":
                if db_file is not None:
                    return {
                        "status": "error",
                        "message": "db_file is only supported when mode='embedded' (use open_project in gRPC mode).",
                    }
                kwargs: Dict[str, Any] = {"batch": not show_gui}
                if version is not None:
                    kwargs["version"] = version
                if port is not None:
                    kwargs["port"] = port
                client = await asyncio.to_thread(pymech.launch_mechanical, **kwargs)
            else:
                if show_gui or port is not None:
                    return {
                        "status": "error",
                        "message": "show_gui and port are only supported when mode='grpc'.",
                    }
                app_kwargs: Dict[str, Any] = {}
                if db_file is not None:
                    app_kwargs["db_file"] = db_file
                if version is not None:
                    app_kwargs["version"] = version
                client = await self._run_embedded(pymech.App, **app_kwargs)

            sid = self._next_id()
            raw_ver = getattr(client, "version", None)
            raw_dir = getattr(client, "project_directory", None)
            session = MechanicalSession(
                session_id=sid,
                mode=mode,
                client=client,
                version=None if raw_ver is None else str(raw_ver),
                project_directory=None if raw_dir is None else str(raw_dir),
            )
            self.sessions[sid] = session
            return {
                "status": "success",
                "session_id": sid,
                "mode": mode,
                "version": session.version,
                "project_directory": session.project_directory,
            }
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    async def connect_session(self, port: int, ip: str = "localhost") -> Dict[str, Any]:
        """Connect to an already-running Mechanical gRPC session."""
        try:
            import ansys.mechanical.core as pymech
        except ImportError:
            return {"status": "error", "message": "PyMechanical (ansys-mechanical-core) is not installed."}

        try:
            client = await asyncio.to_thread(pymech.connect_to_mechanical, ip=ip, port=port)
            sid = self._next_id()
            raw_ver = getattr(client, "version", None)
            raw_dir = getattr(client, "project_directory", None)
            session = MechanicalSession(
                session_id=sid,
                mode="grpc",
                client=client,
                version=None if raw_ver is None else str(raw_ver),
                project_directory=None if raw_dir is None else str(raw_dir),
            )
            self.sessions[sid] = session
            return {
                "status": "success",
                "session_id": sid,
                "mode": "grpc",
                "version": session.version,
                "project_directory": session.project_directory,
            }
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    async def _exec(self, session: MechanicalSession, script: str) -> Any:
        if session.mode == "grpc":
            return await asyncio.to_thread(session.client.run_python_script, script)
        return await self._run_embedded(session.client.execute_script, script)

    async def _exec_json(
        self, session: MechanicalSession, script_builder: Callable[[Optional[str]], str]
    ) -> Dict[str, Any]:
        """Execute a script that produces JSON, using a temp file fallback for embedded mode."""
        if session.mode == "grpc":
            raw = await self._exec(session, script_builder(None))
            return json.loads("" if raw is None else str(raw))

        work_dir = self._ensure_work_dir()
        fd, tmp_path = tempfile.mkstemp(prefix="mcp_out_", suffix=".json", dir=str(work_dir))
        os.close(fd)
        try:
            raw = await self._exec(session, script_builder(tmp_path))
            content = Path(tmp_path).read_text(encoding="utf-8")
            if content.strip():
                return json.loads(content)
            return json.loads("" if raw is None else str(raw))
        finally:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass

    async def _run_json_tool(
        self,
        session_id: Optional[str],
        label: str,
        script_builder: Callable[[Optional[str]], str],
    ) -> Dict[str, Any]:
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}
        try:
            payload = await self._exec_json(session, script_builder)
        except Exception as exc:
            return {"status": "error", "message": f"Failed to {label}: {exc}"}
        if payload.get("status") == "success":
            payload.setdefault("session_id", session.session_id)
        return payload

    async def run_script(self, script: str, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Execute a Python/IronPython script inside an active Mechanical session."""
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}
        try:
            output = await self._exec(session, script)
            return {
                "status": "success",
                "session_id": session.session_id,
                "output": "" if output is None else str(output),
            }
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    async def get_model_summary(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Inspect the active Mechanical model tree and return structured audit warnings."""
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}
        try:
            summary = await self._exec_json(session, build_model_summary_script)
        except Exception as exc:
            return {"status": "error", "message": f"Failed to collect model summary: {exc}"}
        return {
            "status": "success",
            "session_id": session.session_id,
            "summary": summary,
            "warnings": build_audit_warnings(summary),
        }

    async def import_geometry(self, file_path: str, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Import a CAD geometry file into the active Mechanical session."""
        target = Path(file_path).resolve()
        if not target.exists():
            return {"status": "error", "message": f"Geometry file not found: {target}"}
        return await self._run_json_tool(
            session_id,
            "import geometry",
            lambda json_path: build_import_geometry_script(str(target), json_out_path=json_path),
        )

    async def create_automatic_contacts(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Auto-detect contact pairs across bodies in the active Mechanical model."""
        return await self._run_json_tool(
            session_id,
            "create automatic contacts",
            build_auto_contacts_script,
        )

    async def set_contact_type(
        self,
        contact_name: str,
        contact_type: str,
        friction_coeff: Optional[float] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update a named contact region's ContactType and optional FrictionCoefficient."""
        return await self._run_json_tool(
            session_id,
            "update contact type",
            lambda json_path: build_set_contact_type_script(
                contact_name=contact_name,
                contact_type=contact_type,
                friction_coeff=friction_coeff,
                json_out_path=json_path,
            ),
        )

    async def generate_mesh(
        self,
        element_size: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate the FE mesh, optionally setting an explicit unit-tagged element_size (e.g. '5 [mm]')."""
        return await self._run_json_tool(
            session_id,
            "generate mesh",
            lambda json_path: build_generate_mesh_script(element_size=element_size, json_out_path=json_path),
        )

    async def add_fixed_support(
        self,
        analysis_name: Optional[str] = None,
        named_selection: Optional[str] = None,
        face_ids: Optional[List[int]] = None,
        face_area_filter: Optional[Dict[str, float]] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add a FixedSupport via Named Selection, explicit face IDs, or face area filter."""
        if named_selection is None and face_ids is None and face_area_filter is None:
            return {
                "status": "error",
                "message": "Provide named_selection, face_ids, or face_area_filter.",
            }
        return await self._run_json_tool(
            session_id,
            "add fixed support",
            lambda json_path: build_add_fixed_support_script(
                analysis_name=analysis_name,
                named_selection=named_selection,
                face_ids=face_ids,
                face_area_filter=face_area_filter,
                json_out_path=json_path,
            ),
        )

    async def run_modal_analysis(
        self,
        num_modes: int = 6,
        analysis_name: Optional[str] = None,
        prestress_analysis_name: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Solve a Modal analysis (optionally pre-stressed from a Static Structural analysis)."""
        if num_modes < 1:
            return {"status": "error", "message": "num_modes must be >= 1."}
        return await self._run_json_tool(
            session_id,
            "run modal analysis",
            lambda json_path: build_run_modal_script(
                num_modes=num_modes,
                analysis_name=analysis_name,
                prestress_analysis_name=prestress_analysis_name,
                json_out_path=json_path,
            ),
        )

    async def save_project(self, file_path: str, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Save the active Mechanical database to a .mechdb file."""
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}
        target = Path(file_path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if session.mode == "embedded":
                await self._run_embedded(session.client.save_as, str(target))
                return {"status": "success", "session_id": session.session_id, "file_path": str(target)}
            payload = await self._exec_json(
                session, lambda json_path: build_save_project_script(str(target), json_out_path=json_path)
            )
            payload.setdefault("session_id", session.session_id)
            return payload
        except Exception as exc:
            return {"status": "error", "message": f"Failed to save project: {exc}"}

    async def open_project(self, file_path: str, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Open an existing .mechdb project in an active Mechanical session."""
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}
        target = Path(file_path).resolve()
        if not target.exists():
            return {"status": "error", "message": f"Project file not found: {target}"}
        try:
            if session.mode == "embedded":
                await self._run_embedded(session.client.open, str(target))
                return {"status": "success", "session_id": session.session_id, "file_path": str(target)}
            payload = await self._exec_json(
                session, lambda json_path: build_open_project_script(str(target), json_out_path=json_path)
            )
            payload.setdefault("session_id", session.session_id)
            return payload
        except Exception as exc:
            return {"status": "error", "message": f"Failed to open project: {exc}"}

    async def export_contour_image(
        self,
        session_id: Optional[str] = None,
        result_name: Optional[str] = None,
        output_path: Optional[str] = None,
        fit_camera: bool = True,
        return_image: bool = True,
    ) -> Dict[str, Any]:
        """Export a Mechanical viewport or named result contour plot as PNG."""
        session, err = self._require_session(session_id)
        if err is not None or session is None:
            return err or {"status": "error", "message": "No active Mechanical session."}

        if output_path:
            target = Path(output_path).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            self._image_counter += 1
            target = (self._ensure_work_dir() / f"contour_{self._image_counter}.png").resolve()

        try:
            payload = await self._exec_json(
                session,
                lambda json_path: build_export_image_script(
                    output_path=str(target),
                    result_name=result_name,
                    fit_camera=fit_camera,
                    json_out_path=json_path,
                ),
            )
        except Exception as exc:
            return {"status": "error", "message": f"Failed to export contour image: {exc}"}

        if payload.get("status") != "success":
            return payload

        if not target.exists() or target.stat().st_size == 0:
            return {"status": "error", "message": f"Exported image not found or empty: {target}"}

        response: Dict[str, Any] = {
            "status": "success",
            "session_id": session.session_id,
            "image_path": str(target),
            "size_bytes": target.stat().st_size,
            "activated_result": payload.get("activated_result"),
            "mime_type": "image/png",
        }
        if return_image:
            raw_bytes = await asyncio.to_thread(target.read_bytes)
            response["_image_base64"] = base64.b64encode(raw_bytes).decode("ascii")
        return response

    async def close_session(self, session_id: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        """Close a specific (or latest) Mechanical session and always drop it from memory."""
        session = self._resolve(session_id)
        if session is None:
            msg = (
                "No active Mechanical session to close."
                if not self.sessions
                else f"Mechanical session '{session_id}' not found."
            )
            return {"status": "error", "message": msg}

        self.sessions.pop(session.session_id, None)
        try:
            if session.mode == "grpc":
                await asyncio.to_thread(session.client.exit, force=force)
            else:
                await self._run_embedded(session.client.close)
            return {
                "status": "success",
                "session_id": session.session_id,
                "mode": session.mode,
                "closed": True,
            }
        except Exception as exc:
            return {
                "status": "error",
                "session_id": session.session_id,
                "removed": True,
                "message": str(exc),
            }

    async def close_all_sessions(self, force: bool = False) -> Dict[str, Any]:
        """Close every active Mechanical session."""
        results: List[Dict[str, Any]] = []
        for sid in list(self.sessions.keys()):
            results.append(await self.close_session(session_id=sid, force=force))
        all_ok = all(r.get("status") == "success" for r in results)
        return {
            "status": "success" if all_ok else "partial_error",
            "closed_count": sum(1 for r in results if r.get("status") == "success"),
            "results": results,
        }
