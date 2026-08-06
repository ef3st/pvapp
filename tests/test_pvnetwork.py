import pandas as pd
import pandapower as pp
import pytest

from pvapp.backend.pandapower_network.TypedDict_elements_params import (
    BusParams,
    ExtGridParams,
    LineParams,
    SGenParams,
)
from pvapp.backend.pandapower_network.pvnetwork import (
    LINK_ERR_DUPLICATE,
    LINK_ERR_SAME_BUS,
    LINK_ERR_VOLTAGE_MISMATCH,
    LINK_OK,
    PlantPowerGrid,
)


def _build_star_with_wrapper() -> PlantPowerGrid:
    grid = PlantPowerGrid()
    center = grid.create_bus(BusParams(vn_kv=20.0, name="B0_center"))
    grid.add_active_element("ext_grid", ExtGridParams(bus=center, vm_pu=1.0, name="Grid"))
    for i in range(1, 6):
        tip = grid.create_bus(BusParams(vn_kv=20.0, name=f"B{i}_tip"))
        grid.link_buses(
            LineParams(
                from_bus=center,
                to_bus=tip,
                length_km=0.2,
                std_type="NAYY 4x50 SE",
                in_service=True,
                name=f"L0_{i}",
            )
        )
        grid.add_active_element(
            "sgen", SGenParams(bus=tip, p_mw=0.5, q_mvar=0.0, name=f"PV_{i}")
        )
    return grid


def test_integrated_star_grid_matches_reference(star_grid_6bus):
    actual = _build_star_with_wrapper().net
    assert len(actual.bus) == len(star_grid_6bus.bus) == 6
    assert len(actual.line) == len(star_grid_6bus.line) == 5
    assert len(actual.sgen) == len(star_grid_6bus.sgen) == 5
    assert len(actual.ext_grid) == 1
    pd.testing.assert_series_equal(actual.bus["name"], star_grid_6bus.bus["name"])
    pd.testing.assert_series_equal(actual.line["from_bus"], star_grid_6bus.line["from_bus"])
    pd.testing.assert_series_equal(actual.line["to_bus"], star_grid_6bus.line["to_bus"])


def test_save_adn_load_roundtrip(tmp_path):
    grid = _build_star_with_wrapper()
    path = tmp_path / "grid.json"
    assert grid.save(str(path)) is grid
    loaded = PlantPowerGrid(str(path))
    assert list(loaded.net.bus.name) == list(grid.net.bus.name)
    assert list(loaded.net.sgen.p_mw) == list(grid.net.sgen.p_mw)


def test_update_get_bus():
    grid = PlantPowerGrid()
    idx = grid.create_bus(BusParams(vn_kv=20.0, name="old"))
    grid.update_bus(idx, BusParams(name="new", vn_kv=15.0))
    assert grid.get_element("bus", name="new", column="index") == idx
    assert grid.get_element("bus", index=idx, column="vn_kv") == 15.0
    assert grid.get_element("line", index=idx) is None
    assert grid.get_element("bus", name="missing") is None
    with pytest.raises(ValueError, match="does not exist"):
        grid.update_bus(999, BusParams(name="nope"))


def test_available_link_reports_each_rule():
    grid = PlantPowerGrid()
    a = BusParams(name="A", vn_kv=20.0)
    b = BusParams(name="B", vn_kv=20.0)
    grid.create_bus(a)
    grid.create_bus(b)
    assert grid.available_link(a, a) == LINK_ERR_SAME_BUS
    assert grid.available_link(a, BusParams(name="C", vn_kv=10.0)) == LINK_ERR_VOLTAGE_MISMATCH
    assert grid.available_link(a, b) == LINK_OK
    grid.link_buses(LineParams(from_bus=0, to_bus=1, length_km=0.1, std_type="NAYY 4x50 SE"))
    assert grid.available_link(a, b) == LINK_ERR_DUPLICATE
    assert grid.get_bus_links(0, 1) == ["line"]


def test_active_element_validation_and_counts():
    grid = PlantPowerGrid()
    bus = grid.create_bus(BusParams(vn_kv=20.0, name="B"))
    grid.add_active_element("sgen", SGenParams(bus=bus, p_mw=0.2, q_mvar=0.0, name="PV"))
    grid.add_active_element("ext_grid", ExtGridParams(bus=bus, vm_pu=1.0))
    assert grid.get_n_nodes_links() == 1
    assert grid.get_n_active_elements() == 2
    with pytest.raises(ValueError, match="Unsupported"):
        grid.add_active_element("load", {})


def test_update_sgen_power_can_filter_by_name():
    grid = PlantPowerGrid()
    bus = grid.create_bus(BusParams(vn_kv=20.0, name="B"))
    grid.add_active_element("sgen", SGenParams(bus=bus, p_mw=0.1, q_mvar=0.0, name="roof PV"))
    grid.add_active_element("sgen", SGenParams(bus=bus, p_mw=0.2, q_mvar=0.0, name="wind"))
    grid.update_sgen_power(type="PV", power=0.9)
    assert list(grid.net.sgen.p_mw) == [0.9, 0.2]
    with pytest.raises(ValueError):
        grid.update_sgen_power(power=None)
    with pytest.raises(TypeError):
        grid.update_sgen_power(power="1")


def test_prerequisites_detect_invalid_and_accept_runnable_grid():
    empty = PlantPowerGrid()
    errors = empty.check_prerequisites()
    assert "The network has no buses." in errors
    assert any("No power source" in error for error in errors)

    valid = PlantPowerGrid()
    bus = valid.create_bus(BusParams(vn_kv=20.0, name="B"))
    valid.add_active_element("ext_grid", ExtGridParams(bus=bus, vm_pu=1.0))
    assert valid.check_prerequisites() == []


def test_summaries_and_connections_include_elements():
    grid = _build_star_with_wrapper()
    summary = grid.summarize_buses()
    assert len(summary) == 6
    assert {item["type"] for item in summary.at[0, "elements"]} == {"line", "ext_grid"}
    connections = grid.bus_connections()
    assert len(connections) == 5
    assert set(connections["type"]) == {"line"}


def test_steady_state_run_returns_dataframe():
    grid = _build_star_with_wrapper()
    errors, result = grid.runnet(return_df=True)
    assert errors == []
    assert result is not None and len(result) == 1
    assert any(column[0] == "res_bus" for column in result.columns)


@pytest.mark.parametrize("method", ["add_transformer", "add_switch", "add_passive_element", "add_sensors"])
def test_placeholders_raise_not_implemented(method):
    with pytest.raises(NotImplementedError):
        getattr(PlantPowerGrid(), method)()
