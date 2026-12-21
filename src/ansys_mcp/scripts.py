"""IronPython 2.7 / CPython 3.x compatible Mechanical script builders and audit checks."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional


def build_model_summary_script(json_out_path: Optional[str] = None) -> str:
    """Return a read-only Mechanical script that serializes the model tree as JSON."""
    write_snippet = ""
    if json_out_path is not None:
        write_snippet = (
            f"with open({json.dumps(json_out_path)}, 'w') as _f:\n"
            f"    _f.write(_payload)\n"
        )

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
    _skip = set(["AnalysisSettings", "Solution", "InitialCondition"])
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
{write_snippet}_payload
"""


def build_export_image_script(
    output_path: str,
    result_name: Optional[str] = None,
    fit_camera: bool = True,
    json_out_path: Optional[str] = None,
) -> str:
    """Return a Mechanical script that optionally activates a result and exports a PNG."""
    write_snippet = ""
    if json_out_path is not None:
        write_snippet = (
            f"with open({json.dumps(json_out_path)}, 'w') as _f:\n"
            f"    _f.write(_payload)\n"
        )

    return f"""
import json

_target_name = {json.dumps(result_name)}
_out_path = {json.dumps(output_path)}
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
{write_snippet}_payload
"""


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
