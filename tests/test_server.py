import ast
import asyncio
import base64
import json
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from ansys_mcp import __version__
from ansys_mcp.scripts import (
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
from ansys_mcp.sessions import MechanicalManager, detect_ansys_root
from ansys_mcp import server as srv


def run(coro):
    return asyncio.run(coro)


def fake_pymech_modules(fake_pymech):
    return {
        "ansys": SimpleNamespace(mechanical=SimpleNamespace(core=fake_pymech)),
        "ansys.mechanical": SimpleNamespace(core=fake_pymech),
        "ansys.mechanical.core": fake_pymech,
    }


def test_generated_scripts_are_valid_python():
    ast.parse(build_model_summary_script())
    ast.parse(build_model_summary_script(json_out_path=r"C:\tmp\summary.json"))
    ast.parse(build_export_image_script(output_path=r"C:\tmp\out.png"))
    ast.parse(
        build_export_image_script(
            output_path=r"C:\tmp\out.png",
            result_name="Total Deformation",
            fit_camera=False,
            json_out_path=r"C:\tmp\res.json",
        )
    )
    ast.parse(build_import_geometry_script(r"C:\tmp\part.agdb"))
    ast.parse(build_auto_contacts_script())
    ast.parse(build_set_contact_type_script("Contact Region", "Frictional", friction_coeff=0.2))
    ast.parse(build_generate_mesh_script(element_size="5 [mm]"))
    ast.parse(build_add_fixed_support_script(named_selection="Bolts"))
    ast.parse(build_add_fixed_support_script(face_ids=[1, 2, 3]))
    ast.parse(build_add_fixed_support_script(face_area_filter={"target_area": 3.1376, "tolerance": 0.01}))
    ast.parse(build_run_modal_script(num_modes=6, prestress_analysis_name="Static Structural"))
    ast.parse(build_save_project_script(r"C:\tmp\model.mechdb"))
    ast.parse(build_open_project_script(r"C:\tmp\model.mechdb"))
    assert "ANSYSAnalysisSettings" in build_model_summary_script()
    # Regression guard: optional None values must serialize as Python None, never JSON null.
    for script in (
        build_export_image_script(output_path=r"C:\tmp\out.png", result_name=None),
        build_set_contact_type_script("Contact Region", "Bonded", friction_coeff=None),
        build_add_fixed_support_script(face_area_filter={"target_area": 3.1376}),
        build_run_modal_script(num_modes=6),
    ):
        assert "= null" not in script
        assert "None" in script
    assert "_sol_status != \"Done\"" in build_run_modal_script(num_modes=6)


def test_detect_ansys_root_prefers_explicit_env(monkeypatch):
    monkeypatch.setenv("ANSYS_ROOT", r"D:\Explicit")
    monkeypatch.setenv("AWP_ROOT261", r"D:\Fallback261")
    assert detect_ansys_root() == r"D:\Explicit"

    monkeypatch.delenv("ANSYS_ROOT")
    monkeypatch.setenv("AWP_ROOT252", r"D:\Fallback252")
    assert detect_ansys_root() == r"D:\Fallback261"


def test_check_status_uses_find_spec(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    assert not mgr.working_directory.exists()

    with patch("importlib.util.find_spec", return_value=object()):
        ok = mgr.check_status()
    assert ok["status"] == "available"
    assert ok["pymechanical_installed"] is True
    assert ok["active_sessions"] == 0

    with patch("importlib.util.find_spec", return_value=None):
        missing = mgr.check_status()
    assert missing["status"] == "not_found"
    assert missing["pymechanical_installed"] is False


def test_grpc_session_lifecycle(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    mock_client = Mock(version="2026 R1", project_directory=str(tmp_path))
    fake_pymech = SimpleNamespace(
        launch_mechanical=Mock(return_value=mock_client),
        connect_to_mechanical=Mock(return_value=mock_client),
    )

    with patch.dict(sys.modules, fake_pymech_modules(fake_pymech)):
        bad = run(mgr.create_session(mode="grpc", db_file="model.mechdb"))
        assert bad["status"] == "error"

        created = run(mgr.create_session(mode="grpc", version=261))
        assert created["status"] == "success"
        assert created["session_id"] == "mech-1"
        assert created["mode"] == "grpc"
        fake_pymech.launch_mechanical.assert_called_once_with(batch=True, version=261)

        connected = run(mgr.connect_session(port=10000, ip="127.0.0.1"))
        assert connected["session_id"] == "mech-2"

    assert mgr.list_sessions()["total"] == 2
    closed = run(mgr.close_session(session_id="mech-1", force=True))
    assert closed == {"status": "success", "session_id": "mech-1", "mode": "grpc", "closed": True}
    mock_client.exit.assert_called_once_with(force=True)
    assert mgr.list_sessions()["total"] == 1


def test_embedded_session_uses_dedicated_thread_and_json_file_fallback(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    seen_threads = []
    sample_summary = {
        "bodies": [{"name": "Bracket", "material": "Structural Steel"}],
        "mesh": {"nodes": 6191, "elements": 2930},
        "contacts": [{"name": "Bond1", "contact_type": "Bonded", "suppressed": False}],
        "analyses": [
            {
                "name": "Modal",
                "type": "Modal",
                "boundary_conditions": [{"name": "Fixed Support", "category": "FixedSupport", "suppressed": False}],
                "results": [],
            }
        ],
        "errors": [],
    }

    class FakeApp:
        version = "261"
        project_directory = str(tmp_path)

        def __init__(self, db_file=None, version=None):
            seen_threads.append(threading.current_thread())
            self.db_file = db_file
            self.version_arg = version
            self.closed = False

        def execute_script(self, script):
            seen_threads.append(threading.current_thread())
            # Simulate embedded execute_script writing JSON to the temp path and returning None.
            ns = {}
            for line in script.splitlines():
                if line.startswith("with open("):
                    path_literal = line.split("with open(", 1)[1].split(", 'w')", 1)[0]
                    out_file = eval(path_literal, ns)
                    with open(out_file, "w", encoding="utf-8") as fh:
                        fh.write(json.dumps(sample_summary))
            return None

        def close(self):
            seen_threads.append(threading.current_thread())
            self.closed = True

    fake_pymech = SimpleNamespace(App=FakeApp)
    with patch.dict(sys.modules, fake_pymech_modules(fake_pymech)):
        bad = run(mgr.create_session(mode="embedded", show_gui=True))
        assert bad["status"] == "error"

        created = run(mgr.create_session(mode="embedded", version=261, db_file="bracket.mechdb"))
        assert created["status"] == "success"
        assert created["mode"] == "embedded"

    summary = run(mgr.get_model_summary())
    assert summary["status"] == "success"
    assert summary["summary"]["mesh"]["elements"] == 2930
    assert any("Bonded" in w for w in summary["warnings"])
    assert any("Fixed Support" in w for w in summary["warnings"])

    app_instance = mgr.sessions["mech-1"].client
    closed = run(mgr.close_all_sessions())
    assert closed["status"] == "success"
    assert closed["closed_count"] == 1
    assert app_instance.closed is True

    # All embedded calls executed on the exact same dedicated non-main thread.
    assert len(seen_threads) == 3
    assert len({t.ident for t in seen_threads}) == 1
    assert seen_threads[0] is not threading.current_thread()
    mgr._embedded_executor.shutdown(wait=True)


def test_run_script_does_not_block_event_loop(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    caller_thread = threading.current_thread()
    worker_threads = []

    def slow_script(script):
        worker_threads.append(threading.current_thread())
        time.sleep(0.05)
        return "42"

    mock_client = Mock()
    mock_client.run_python_script.side_effect = slow_script
    with patch.dict(sys.modules, fake_pymech_modules(SimpleNamespace(launch_mechanical=Mock(return_value=mock_client)))):
        run(mgr.create_session(mode="grpc"))

    async def scenario():
        ticks = []

        async def ticker():
            for i in range(3):
                await asyncio.sleep(0.01)
                ticks.append(i)

        res, _ = await asyncio.gather(mgr.run_script("40+2"), ticker())
        return res, ticks

    result, ticks = run(scenario())
    assert result["status"] == "success"
    assert result["output"] == "42"
    assert len(ticks) == 3
    assert worker_threads and worker_threads[0] is not caller_thread


def test_build_audit_warnings_unmeshed_and_free_free():
    warnings = build_audit_warnings(
        {
            "mesh": {"nodes": 0, "elements": 0},
            "contacts": [],
            "analyses": [{"name": "Modal", "type": "Modal", "boundary_conditions": []}],
        }
    )
    assert any("unmeshed" in w for w in warnings)
    assert any("free-free" in w for w in warnings)


def test_export_contour_image_grpc_and_error(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    out_png = tmp_path / "mode1.png"
    png_bytes = b"\x89PNG\r\n\x1a\nfake"

    def fake_exec(script):
        if "MissingResult" in script:
            return json.dumps({"status": "error", "message": "Result not found: MissingResult"})
        out_png.write_bytes(png_bytes)
        return json.dumps({"status": "success", "activated_result": "Total Deformation", "image_path": str(out_png)})

    mock_client = Mock()
    mock_client.run_python_script.side_effect = fake_exec
    with patch.dict(sys.modules, fake_pymech_modules(SimpleNamespace(launch_mechanical=Mock(return_value=mock_client)))):
        run(mgr.create_session(mode="grpc"))

    ok = run(mgr.export_contour_image(result_name="Total Deformation", output_path=str(out_png)))
    assert ok["status"] == "success"
    assert base64.b64decode(ok["_image_base64"]) == png_bytes

    no_img = run(mgr.export_contour_image(output_path=str(out_png), return_image=False))
    assert "_image_base64" not in no_img

    err = run(mgr.export_contour_image(result_name="MissingResult", output_path=str(out_png)))
    assert err["status"] == "error"
    assert "Result not found" in err["message"]


def test_close_session_drops_stale_handle_on_exit_error(tmp_path):
    mgr = MechanicalManager(work_dir=tmp_path / "work")
    broken = Mock()
    broken.exit.side_effect = RuntimeError("process vanished")
    with patch.dict(sys.modules, fake_pymech_modules(SimpleNamespace(launch_mechanical=Mock(return_value=broken)))):
        run(mgr.create_session(mode="grpc"))

    res = run(mgr.close_session(session_id="mech-1"))
    assert res["status"] == "error"
    assert res["removed"] is True
    assert mgr.list_sessions()["total"] == 0


def test_phase2_typed_workflow_methods(tmp_path):
    cad = tmp_path / "bracket.agdb"
    cad.write_bytes(b"cad")
    mechdb = tmp_path / "saved.mechdb"

    mgr = MechanicalManager(work_dir=tmp_path / "work")
    responses = [
        {"status": "success", "file_path": str(cad), "body_count": 2, "bodies": ["A", "B"]},
        {"status": "success", "contact_count": 1, "contacts": [{"name": "Contact Region", "contact_type": "Bonded"}]},
        {"status": "success", "name": "Contact Region", "contact_type": "Frictional", "friction_coeff": 0.2},
        {"status": "success", "element_size": "5 [mm]", "nodes": 6191, "elements": 2930},
        {"status": "success", "analysis": "Modal", "support_name": "Fixed Support", "selector": "face_area_filter", "entity_count": 6},
        {"status": "success", "analysis_name": "Modal", "modes": [{"mode": 1, "frequency_hz": 2246.8, "period_ms": 0.4451}]},
        {"status": "success", "file_path": str(mechdb)},
        {"status": "success", "file_path": str(mechdb)},
    ]
    mock_client = Mock()
    mock_client.run_python_script.side_effect = [json.dumps(r) for r in responses]
    with patch.dict(sys.modules, fake_pymech_modules(SimpleNamespace(launch_mechanical=Mock(return_value=mock_client)))):
        run(mgr.create_session(mode="grpc"))

    assert run(mgr.import_geometry(str(tmp_path / "missing.agdb")))["status"] == "error"
    assert run(mgr.add_fixed_support())["status"] == "error"
    assert run(mgr.run_modal_analysis(num_modes=0))["status"] == "error"
    assert run(mgr.open_project(str(tmp_path / "missing.mechdb")))["status"] == "error"

    assert run(mgr.import_geometry(str(cad)))["body_count"] == 2
    assert run(mgr.create_automatic_contacts())["contact_count"] == 1
    assert run(mgr.set_contact_type("Contact Region", "Frictional", friction_coeff=0.2))["contact_type"] == "Frictional"
    assert run(mgr.generate_mesh(element_size="5 [mm]"))["elements"] == 2930
    assert run(mgr.add_fixed_support(face_area_filter={"target_area": 3.1376}))["entity_count"] == 6
    assert run(mgr.run_modal_analysis(num_modes=6))["modes"][0]["frequency_hz"] == 2246.8
    assert run(mgr.save_project(str(mechdb)))["status"] == "success"
    mechdb.write_bytes(b"db")
    assert run(mgr.open_project(str(mechdb)))["status"] == "success"


def test_mcp_handlers_and_image_content():
    assert __version__ == "0.2.0"

    resources = run(srv.handle_list_resources())
    assert {str(r.uri) for r in resources} == {"ansys-mcp://status", "ansys-mcp://sessions"}

    with pytest.raises(ValueError, match="Unknown resource"):
        run(srv.handle_read_resource("ansys-mcp://unknown"))

    tools = run(srv.handle_list_tools())
    names = {t.name for t in tools}
    assert names == {
        "check_status",
        "create_session",
        "connect_session",
        "list_sessions",
        "close_session",
        "close_all_sessions",
        "run_script",
        "get_model_summary",
        "import_geometry",
        "create_automatic_contacts",
        "set_contact_type",
        "generate_mesh",
        "add_fixed_support",
        "run_modal_analysis",
        "save_project",
        "open_project",
        "export_contour_image",
    }

    b64 = base64.b64encode(b"fake-png").decode("ascii")
    mocked = {
        "status": "success",
        "session_id": "mech-1",
        "image_path": "C:/tmp/mode1.png",
        "size_bytes": 8,
        "activated_result": "Total Deformation",
        "mime_type": "image/png",
        "_image_base64": b64,
    }
    with patch.object(srv.manager, "export_contour_image", return_value=mocked):
        blocks = run(srv.handle_call_tool("export_contour_image", {"result_name": "Total Deformation"}))

    assert len(blocks) == 2
    assert blocks[0].type == "text"
    assert "_image_base64" not in json.loads(blocks[0].text)
    assert blocks[1].type == "image"
    assert blocks[1].mimeType == "image/png"
    assert blocks[1].data == b64

    unknown = run(srv.handle_call_tool("nope", {}))
    assert json.loads(unknown[0].text)["status"] == "error"
