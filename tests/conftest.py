import json
import sys
import types
from pathlib import Path

import pandas as pd
import pandapower as pp
import pytest



from pvapp.tools import logger as app_logger

tools_package = types.ModuleType("tools")
tools_package.logger = app_logger
sys.modules.setdefault("tools", tools_package)
sys.modules.setdefault("tools.logger", app_logger)


@pytest.fixture
def site_payload() -> dict:
    return {
        "name": "Ravenna Test Site",
        "coordinates": {"lat": 44.3603615, "lon": 12.2144328},
        "altitude": 0,
        "tz": "Europe/Rome",
    }


@pytest.fixture(params=[
    {"type": "FixedMount", "params": {"surface_tilt": 30, "surface_azimuth": 180}},
    {
        "type": "SingleAxisTrackerMount",
        "params": {
            "axis_tilt": 0,
            "axis_azimuth": 180,
            "max_angle": 45.0,
            "cross_axis_tilt": 0.0,
            "gcr": 0.35,
            "backtrack": True,
        },
    },
])
def mount_payload(request) -> dict:
    return request.param


@pytest.fixture
def plant_payload(mount_payload) -> dict:
    return {
        "name": "Test Plant",
        "module": {
            "origin": "Custom",
            "name": "Test module",
            "model": {
                "alpha_sc": 0.004,
                "a_ref": 1.5,
                "I_L_ref": 9.5,
                "I_o_ref": 1e-10,
                "R_sh_ref": 200.0,
                "R_s": 0.4,
                "Adjust": 0.0,
            },
        },
        "inverter": {
            "origin": "Custom",
            "name": "Inv 650",
            "model": {"pdc0": 650.0},
        },
        "mount": mount_payload,
    }


@pytest.fixture
def star_grid_6bus():
    net = pp.create_empty_network()
    center = pp.create_bus(net, vn_kv=20.0, name="B0_center")
    tips = [pp.create_bus(net, vn_kv=20.0, name=f"B{i}_tip") for i in range(1, 6)]
    pp.create_ext_grid(net, bus=center, vm_pu=1.0, name="Grid")
    for i, tip in enumerate(tips, start=1):
        pp.create_line(
            net,
            from_bus=center,
            to_bus=tip,
            length_km=0.2,
            std_type="NAYY 4x50 SE",
            in_service=True,
            name=f"L0_{i}",
        )
        pp.create_sgen(net, bus=tip, p_mw=0.5, q_mvar=0.0, name=f"PV_{i}")
    return net


@pytest.fixture
def configured_grid_path(tmp_path: Path, star_grid_6bus) -> Path:
    path = tmp_path / "grid.json"
    pp.to_json(star_grid_6bus, str(path))
    return path


@pytest.fixture
def complete_plant_dir(
    tmp_path: Path,
    site_payload: dict,
    plant_payload: dict,
    configured_grid_path: Path,
) -> Path:
    folder = tmp_path / "complete_plant"
    folder.mkdir()
    (folder / "site.json").write_text(json.dumps(site_payload), encoding="utf-8")
    (folder / "plant.json").write_text(json.dumps(plant_payload), encoding="utf-8")
    arrays = {
        str(idx): {"modules_per_string": idx + 1, "strings_per_inverter": 2}
        for idx in range(5)
    }
    (folder / "arrays.json").write_text(json.dumps(arrays), encoding="utf-8")
    (folder / "grid.json").write_bytes(configured_grid_path.read_bytes())
    return folder


@pytest.fixture
def result_times() -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=3, freq="h", tz="UTC", name="timestamp")
