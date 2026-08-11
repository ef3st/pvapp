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
    """Helper function to build a star-shaped grid with 6 buses and 5 lines."""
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
    """this test verifies if integrated star grid matches reference

    GIVEN: a valid pandapower network configured as a star grid with 6 buses and 5 lines
    WHEN: I define the grid using the PlantPowerGrid wrapper and compare it to a reference star grid
    THEN: the actual grid matches the reference grid in terms of bus, line, sgen, and ext_grid elements
    """
    actual = _build_star_with_wrapper().net
    assert len(actual.bus) == len(star_grid_6bus.bus) == 6
    assert len(actual.line) == len(star_grid_6bus.line) == 5
    assert len(actual.sgen) == len(star_grid_6bus.sgen) == 5
    assert len(actual.ext_grid) == 1
    pd.testing.assert_series_equal(actual.bus["name"], star_grid_6bus.bus["name"])
    pd.testing.assert_series_equal(actual.line["from_bus"], star_grid_6bus.line["from_bus"])
    pd.testing.assert_series_equal(actual.line["to_bus"], star_grid_6bus.line["to_bus"])


def test_save_adn_load_roundtrip(tmp_path):
    """this test verifies if save and load grid works correctly

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: the grid is saved to a file and then loaded back into PlantPowerGrid
    THEN: the original grid and the loaded grid match in terms of bus names and sgen power values
    """
    grid = _build_star_with_wrapper()
    path = tmp_path / "grid.json"
    assert grid.save(str(path)) is grid
    loaded = PlantPowerGrid(str(path))
    assert list(loaded.net.bus.name) == list(grid.net.bus.name)
    assert list(loaded.net.sgen.p_mw) == list(grid.net.sgen.p_mw)


def test_update_get_bus():
    """This test the validity of the update and get bus methods in the PlantPowerGrid class.

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: a bus is created, updated, and then retrieved using the get_element method
    THEN: the assertions confirm that the bus is updated correctly and can be retrieved by name and index, while non-existent elements return None or raise appropriate errors
    """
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
    """This test verifies that the available_link method reports each rule correctly

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: buses are created and linked, and available_link is called with various bus pairs
    THEN: the assertions confirm that available link reports each rule
    """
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
    """This test verifies the behavior of active element validation and counts.

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: active elements are added and the number of nodes, links, and active elements is queried
    THEN: the assertions confirm that active element validation and counts work correctly
    """
    grid = PlantPowerGrid()
    bus = grid.create_bus(BusParams(vn_kv=20.0, name="B"))
    grid.add_active_element("sgen", SGenParams(bus=bus, p_mw=0.2, q_mvar=0.0, name="PV"))
    grid.add_active_element("ext_grid", ExtGridParams(bus=bus, vm_pu=1.0))
    assert grid.get_n_nodes_links() == 1
    assert grid.get_n_active_elements() == 2
    with pytest.raises(ValueError, match="Unsupported"):
        grid.add_active_element("load", {})


def test_update_sgen_power_can_filter_by_name():
    """This test verifies that the update_sgen_power method can filter by name

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: the update_sgen_power method is called with a specific name filter
    THEN: the assertions confirm that update sgen power can filter by name
    """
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
    """This test verifies that prerequisites detect invalid and accept runnable grid

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: the check_prerequisites method is called on an empty grid and a valid grid
    THEN: the assertions confirm that prerequisites detect invalid and accept runnable grid
    """
    empty = PlantPowerGrid()
    errors = empty.check_prerequisites()
    assert "The network has no buses." in errors
    assert any("No power source" in error for error in errors)

    valid = PlantPowerGrid()
    bus = valid.create_bus(BusParams(vn_kv=20.0, name="B"))
    valid.add_active_element("ext_grid", ExtGridParams(bus=bus, vm_pu=1.0))
    assert valid.check_prerequisites() == []


def test_summaries_and_connections_include_elements():
    """This test verifies that summaries and connections include elements

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: a grid is defined and the summarize_buses and bus_connections methods are called
    THEN: the assertions confirm that summaries and connections include elements
    """
    grid = _build_star_with_wrapper()
    summary = grid.summarize_buses()
    assert len(summary) == 6
    assert {item["type"] for item in summary.at[0, "elements"]} == {"line", "ext_grid"}
    connections = grid.bus_connections()
    assert len(connections) == 5
    assert set(connections["type"]) == {"line"}


def test_steady_state_run_returns_dataframe():
    """This test verifies that the steady state run returns a dataframe

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: the runnet method is called with return_df=True
    THEN: the assertions confirm that steady state run returns dataframe with expected columns 
    """
    grid = _build_star_with_wrapper()
    errors, result = grid.runnet(return_df=True)
    assert errors == []
    assert result is not None and len(result) == 1
    assert any(column[0] == "res_bus" for column in result.columns)


@pytest.mark.parametrize("method", ["add_transformer", "add_switch", "add_passive_element", "add_sensors"])
def test_placeholders_raise_not_implemented(method):
    """This test verifies that placeholders raise not implemented.

    GIVEN: a pandapower network in PlantPowerGrid configured for the scenario
    WHEN: the placeholder methods are called
    THEN: the assertions confirm that placeholders raise not implemented
    """
    with pytest.raises(NotImplementedError):
        getattr(PlantPowerGrid(), method)()
