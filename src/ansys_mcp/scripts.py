"""IronPython 2.7 / CPython 3.x compatible Mechanical script builders and audit checks."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _json_footer(json_out_path: Optional[str]) -> str:
    if json_out_path is None:
        return "_payload\n"
    return (
        f"with open({repr(json_out_path)}, 'w') as _f:\n"
        f"    _f.write(_payload)\n"
        f"_payload\n"
    )


def build_model_summary_script(json_out_path: Optional[str] = None) -> str:
    """Return a read-only Mechanical script that serializes the model tree as JSON."""
    return f"""
import json
from Ansys.Mechanical.DataModel.Enums import DataModelObjectCategory

_summary = {{
    "bodies": [],
    "mesh": {{"nodes": None, "elements": None}},
    "contacts": [],
    "analyses": [],
    "errors": [],
}}

try:
    for _body in Model.Geometry.GetChildren(DataModelObjectCategory.Body, True):
        _entry = {{"name": str(_body.Name)}}
        for _attr, _key in (
            ("Material", "material"),
            ("Suppressed", "suppressed"),
            ("Mass", "mass"),
            ("Volume", "volume"),
        ):
            try:
                _val = getattr(_body, _attr)
                _entry[_key] = _val if isinstance(_val, bool) else str(_val)
            except Exception:
                pass
        _summary["bodies"].append(_entry)
except Exception as _e:
    _summary["errors"].append("bodies: " + str(_e))

try:
    _summary["mesh"]["nodes"] = int(Model.Mesh.Nodes)
    _summary["mesh"]["elements"] = int(Model.Mesh.Elements)
except Exception as _e:
    _summary["errors"].append("mesh: " + str(_e))

try:
    if Model.Connections is not None:
        for _c in Model.Connections.GetChildren(DataModelObjectCategory.ContactRegion, True):
            _entry = {{"name": str(_c.Name)}}
            for _attr, _key in (
                ("ContactType", "contact_type"),
                ("ContactFormulation", "formulation"),
                ("PinballRegion", "pinball_region"),
                ("Suppressed", "suppressed"),
            ):
                try:
                    _val = getattr(_c, _attr)
                    _entry[_key] = _val if isinstance(_val, bool) else str(_val)
                except Exception:
                    pass
            _summary["contacts"].append(_entry)
except Exception as _e:
    _summary["errors"].append("contacts: " + str(_e))

try:
    _skip = set(["AnalysisSettings", "ANSYSAnalysisSettings", "Solution", "InitialCondition"])
    for _a in Model.Analyses:
        _a_entry = {{
            "name": str(_a.Name),
            "type": str(getattr(_a, "AnalysisType", _a.DataModelObjectCategory)),
            "boundary_conditions": [],
            "results": [],
        }}
        for _child in _a.Children:
            _cat = str(_child.DataModelObjectCategory)
            if _cat in _skip:
                continue
            _bc = {{"name": str(_child.Name), "category": _cat}}
            try:
                _bc["suppressed"] = bool(_child.Suppressed)
            except Exception:
                pass
            _a_entry["boundary_conditions"].append(_bc)
        try:
            _sol = _a.Solution
            if _sol is not None:
                for _res in _sol.Children:
                    _rcat = str(_res.DataModelObjectCategory)
                    if _rcat == "SolutionInformation":
                        continue
                    _r_entry = {{"name": str(_res.Name), "category": _rcat}}
                    try:
                        _freq = getattr(_res, "ReportedFrequency", None)
                        if _freq is not None:
                            _r_entry["reported_frequency"] = str(_freq)
                    except Exception:
                        pass
                    _a_entry["results"].append(_r_entry)
        except Exception:
            pass
        _summary["analyses"].append(_a_entry)
except Exception as _e:
    _summary["errors"].append("analyses: " + str(_e))

_payload = json.dumps(_summary)
{_json_footer(json_out_path)}"""


def build_export_image_script(
    output_path: str,
    result_name: Optional[str] = None,
    fit_camera: bool = True,
    json_out_path: Optional[str] = None,
) -> str:
    """Return a Mechanical script that optionally activates a result and exports a PNG."""
    return f"""
import json

_target_name = {repr(result_name)}
_out_path = {repr(output_path)}
_fit_camera = {"True" if fit_camera else "False"}

if _target_name is not None:
    _found = None
    for _a in Model.Analyses:
        if _a.Solution is None:
            continue
        for _child in _a.Solution.Children:
            if str(_child.Name) == _target_name:
                _found = _child
                break
        if _found is not None:
            break
    if _found is None:
        _result = {{"status": "error", "message": "Result not found: " + str(_target_name)}}
    else:
        _found.Activate()
        if _fit_camera:
            ExtAPI.Graphics.Camera.SetFit()
        ExtAPI.Graphics.ExportImage(_out_path)
        _result = {{
            "status": "success",
            "activated_result": str(_found.Name),
            "image_path": _out_path,
        }}
else:
    if _fit_camera:
        ExtAPI.Graphics.Camera.SetFit()
    ExtAPI.Graphics.ExportImage(_out_path)
    _result = {{
        "status": "success",
        "activated_result": None,
        "image_path": _out_path,
    }}

_payload = json.dumps(_result)
{_json_footer(json_out_path)}"""


def build_import_geometry_script(file_path: str, json_out_path: Optional[str] = None) -> str:
    """Import a CAD file using Automatic format detection and return body summary."""
    return f"""
import json
from Ansys.Mechanical.DataModel.Enums import DataModelObjectCategory, GeometryImportPreference
from Ansys.ACT.Mechanical.Utilities import GeometryImportPreferences

_gi = Model.GeometryImportGroup.AddGeometryImport()
_gi.Import({repr(file_path)}, GeometryImportPreference.Format.Automatic, GeometryImportPreferences())
_bodies = [str(_b.Name) for _b in Model.Geometry.GetChildren(DataModelObjectCategory.Body, True)]
_payload = json.dumps({{"status": "success", "file_path": {repr(file_path)}, "body_count": len(_bodies), "bodies": _bodies}})
{_json_footer(json_out_path)}"""


def build_auto_contacts_script(json_out_path: Optional[str] = None) -> str:
    """Ensure Model.Connections exists, auto-detect contact pairs, and list them."""
    return f"""
import json
from Ansys.Mechanical.DataModel.Enums import DataModelObjectCategory

if Model.Connections is None:
    Model.AddConnections()
Model.Connections.CreateAutomaticConnections()

_contacts = []
for _c in Model.Connections.GetChildren(DataModelObjectCategory.ContactRegion, True):
    _contacts.append({{
        "name": str(_c.Name),
        "contact_type": str(_c.ContactType),
        "formulation": str(_c.ContactFormulation),
        "suppressed": bool(_c.Suppressed),
    }})
_payload = json.dumps({{"status": "success", "contact_count": len(_contacts), "contacts": _contacts}})
{_json_footer(json_out_path)}"""


def build_set_contact_type_script(
    contact_name: str,
    contact_type: str,
    friction_coeff: Optional[float] = None,
    json_out_path: Optional[str] = None,
) -> str:
    """Update a named contact region's ContactType and optional FrictionCoefficient."""
    return f"""
import json
from Ansys.Mechanical.DataModel.Enums import ContactType, DataModelObjectCategory

_name = {repr(contact_name)}
_ctype_name = {repr(contact_type)}
_mu = {repr(friction_coeff)}

if Model.Connections is None:
    _result = {{"status": "error", "message": "Model has no Connections group."}}
else:
    _target = None
    for _c in Model.Connections.GetChildren(DataModelObjectCategory.ContactRegion, True):
        if str(_c.Name) == _name:
            _target = _c
            break
    if _target is None:
        _result = {{"status": "error", "message": "Contact not found: " + _name}}
    elif not hasattr(ContactType, _ctype_name):
        _result = {{"status": "error", "message": "Unsupported ContactType: " + _ctype_name}}
    else:
        _target.ContactType = getattr(ContactType, _ctype_name)
        if _mu is not None:
            _target.FrictionCoefficient = float(_mu)
        _result = {{
            "status": "success",
            "name": str(_target.Name),
            "contact_type": str(_target.ContactType),
        }}
        if _mu is not None:
            _result["friction_coeff"] = float(_mu)

_payload = json.dumps(_result)
{_json_footer(json_out_path)}"""


def build_generate_mesh_script(
    element_size: Optional[str] = None,
    json_out_path: Optional[str] = None,
) -> str:
    """Optionally apply an explicit unit-tagged element size and generate the mesh."""
    size_snippet = ""
    if element_size is not None:
        size_snippet = f"Model.Mesh.ElementSize = Quantity({repr(element_size)})\n"

    return f"""
import json

{size_snippet}Model.Mesh.GenerateMesh()
_payload = json.dumps({{
    "status": "success",
    "element_size": str(Model.Mesh.ElementSize),
    "nodes": int(Model.Mesh.Nodes),
    "elements": int(Model.Mesh.Elements),
}})
{_json_footer(json_out_path)}"""


def build_add_fixed_support_script(
    analysis_name: Optional[str] = None,
    named_selection: Optional[str] = None,
    face_ids: Optional[List[int]] = None,
    face_area_filter: Optional[Dict[str, float]] = None,
    json_out_path: Optional[str] = None,
) -> str:
    """Attach a FixedSupport using a Named Selection, explicit face IDs, or face area filter."""
    return f"""
import json
from Ansys.Mechanical.DataModel.Enums import DataModelObjectCategory
from Ansys.ACT.Interfaces.Common import SelectionTypeEnum

_analysis_name = {repr(analysis_name)}
_ns_name = {repr(named_selection)}
_face_ids = {repr(face_ids)}
_area_filter = {repr(face_area_filter)}

_analysis = None
if _analysis_name is not None:
    for _a in Model.Analyses:
        if str(_a.Name) == _analysis_name:
            _analysis = _a
            break
elif len(Model.Analyses) > 0:
    _analysis = Model.Analyses[0]
else:
    _analysis = Model.AddModalAnalysis()

if _analysis is None:
    _result = {{"status": "error", "message": "Analysis not found: " + str(_analysis_name)}}
else:
    _fs = None
    _count = 0
    if _ns_name is not None:
        _ns_obj = None
        if Model.NamedSelections is not None:
            for _ns in Model.NamedSelections.Children:
                if str(_ns.Name) == _ns_name:
                    _ns_obj = _ns
                    break
        if _ns_obj is None:
            _result = {{"status": "error", "message": "Named Selection not found: " + _ns_name}}
        else:
            _fs = _analysis.AddFixedSupport()
            _fs.Location = _ns_obj
            _count = len(_ns_obj.Location.Ids) if _ns_obj.Location is not None else 0
            _result = {{"status": "success", "analysis": str(_analysis.Name), "support_name": str(_fs.Name), "selector": "named_selection", "entity_count": _count}}
    elif _face_ids is not None:
        _sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
        _sel.Ids = [int(_fid) for _fid in _face_ids]
        _fs = _analysis.AddFixedSupport()
        _fs.Location = _sel
        _result = {{"status": "success", "analysis": str(_analysis.Name), "support_name": str(_fs.Name), "selector": "face_ids", "entity_count": len(_face_ids)}}
    elif _area_filter is not None:
        _target = float(_area_filter["target_area"])
        _tol = float(_area_filter.get("tolerance", 0.01))
        _body_idx = int(_area_filter.get("body_index", 0))
        _bodies = Model.Geometry.GetChildren(DataModelObjectCategory.Body, True)
        if _body_idx < 0 or _body_idx >= len(_bodies):
            _result = {{"status": "error", "message": "body_index out of range: " + str(_body_idx)}}
        else:
            _faces = [_f for _f in _bodies[_body_idx].GetGeoBody().Faces if abs(_f.Area - _target) < _tol]
            if not _faces:
                _result = {{"status": "error", "message": "No faces matched target_area=" + str(_target)}}
            else:
                _sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
                _sel.Entities = _faces
                _fs = _analysis.AddFixedSupport()
                _fs.Location = _sel
                _result = {{"status": "success", "analysis": str(_analysis.Name), "support_name": str(_fs.Name), "selector": "face_area_filter", "entity_count": len(_faces)}}
    else:
        _result = {{"status": "error", "message": "Specify named_selection, face_ids, or face_area_filter."}}

_payload = json.dumps(_result)
{_json_footer(json_out_path)}"""


def build_run_modal_script(
    num_modes: int = 6,
    analysis_name: Optional[str] = None,
    prestress_analysis_name: Optional[str] = None,
    json_out_path: Optional[str] = None,
) -> str:
    """Create or reuse a Modal analysis, optionally link pre-stress, solve, and return frequencies."""
    return f"""
import json

_num_modes = int({num_modes})
_analysis_name = {repr(analysis_name)}
_prestress_name = {repr(prestress_analysis_name)}

_modal = None
if _analysis_name is not None:
    for _a in Model.Analyses:
        if str(_a.Name) == _analysis_name:
            _modal = _a
            break
    if _modal is None:
        _result = {{"status": "error", "message": "Modal analysis not found: " + _analysis_name}}
        _payload = json.dumps(_result)
        _modal = False
else:
    for _a in Model.Analyses:
        if "modal" in str(getattr(_a, "AnalysisType", "")).lower():
            _modal = _a
            break
    if _modal is None:
        _modal = Model.AddModalAnalysis()

if _modal is not False:
    _err = None
    if _prestress_name is not None:
        _pre = None
        for _a in Model.Analyses:
            if str(_a.Name) == _prestress_name:
                _pre = _a
                break
        if _pre is None:
            _err = "Pre-stress analysis not found: " + _prestress_name
        else:
            _modal.InitialConditions[0].PreStressICEnvironment = _pre

    if _err is not None:
        _result = {{"status": "error", "message": _err}}
    else:
        _modal.AnalysisSettings.MaximumModesToFind = _num_modes
        _existing = dict()
        for _r in _modal.Solution.Children:
            if str(_r.DataModelObjectCategory) == "TotalDeformation":
                _existing[int(_r.Mode)] = _r
        _defs = []
        for _i in range(1, _num_modes + 1):
            if _i in _existing:
                _d = _existing[_i]
            else:
                _d = _modal.Solution.AddTotalDeformation()
                _d.Mode = _i
            _defs.append((_i, _d))

        _modal.Solve(True)
        _modal.Solution.EvaluateAllResults()
        _sol_status = str(_modal.Solution.Status)
        _messages = []
        try:
            _messages = [str(_m.DisplayString) for _m in ExtAPI.Application.Messages][-5:]
        except Exception:
            pass

        if _sol_status != "Done":
            _hint = ""
            if _prestress_name is not None:
                _hint = " (Check for duplicate boundary conditions on the pre-stressed Modal analysis; it inherits supports from the Static Structural environment.)"
            _result = {{
                "status": "error",
                "message": "Modal solve did not complete cleanly. Solution.Status=" + _sol_status + _hint,
                "solution_status": _sol_status,
                "analysis_name": str(_modal.Name),
                "messages": _messages,
            }}
        else:
            _modes = []
            for _i, _d in _defs:
                _fstr = str(_d.ReportedFrequency)
                _fval = float(_fstr.split()[0])
                _modes.append({{
                    "mode": _i,
                    "result_name": str(_d.Name),
                    "frequency_hz": _fval,
                    "reported_frequency": _fstr,
                    "period_ms": (1000.0 / _fval) if _fval > 0 else 0.0,
                }})

            _result = {{
                "status": "success",
                "solution_status": _sol_status,
                "analysis_name": str(_modal.Name),
                "prestress_analysis": _prestress_name,
                "nodes": int(Model.Mesh.Nodes),
                "elements": int(Model.Mesh.Elements),
                "modes": _modes,
                "messages": _messages,
            }}
    _payload = json.dumps(_result)

{_json_footer(json_out_path)}"""


def build_save_project_script(file_path: str, json_out_path: Optional[str] = None) -> str:
    """Save the active Mechanical project to a .mechdb path."""
    return f"""
import json
_out = {repr(file_path)}
ExtAPI.DataModel.Project.SaveAs(_out)
_payload = json.dumps({{"status": "success", "file_path": _out}})
{_json_footer(json_out_path)}"""


def build_open_project_script(file_path: str, json_out_path: Optional[str] = None) -> str:
    """Open an existing Mechanical .mechdb project."""
    return f"""
import json
_in = {repr(file_path)}
ExtAPI.DataModel.Project.Open(_in)
_payload = json.dumps({{"status": "success", "file_path": _in}})
{_json_footer(json_out_path)}"""


def build_audit_warnings(summary: Dict[str, Any]) -> List[str]:
    """Flag common FEA assumptions from a parsed Mechanical model summary."""
    warnings: List[str] = []

    mesh = summary.get("mesh", {})
    if mesh.get("elements") == 0:
        warnings.append("Model is unmeshed (0 elements).")

    active_contacts = [c for c in summary.get("contacts", []) if not c.get("suppressed")]
    bonded = [c for c in active_contacts if "bonded" in str(c.get("contact_type", "")).lower()]
    if bonded:
        warnings.append(
            f"{len(bonded)} active Bonded contact(s) present (linear tie: no separation or sliding)."
        )

    for analysis in summary.get("analyses", []):
        bcs = [bc for bc in analysis.get("boundary_conditions", []) if not bc.get("suppressed")]
        fixed = [bc for bc in bcs if "fixedsupport" in str(bc.get("category", "")).lower()]
        if fixed:
            warnings.append(
                f"Analysis '{analysis.get('name', '?')}' has {len(fixed)} active Fixed Support(s) "
                "(verify rigid clamping does not artificially stiffen bolted or compliant joints)."
            )
        if not bcs and "modal" in str(analysis.get("type", "")).lower():
            warnings.append(
                f"Modal analysis '{analysis.get('name', '?')}' has no active boundary conditions "
                "(expect free-free rigid-body modes near 0 Hz)."
            )

    return warnings
