import json
from types import SimpleNamespace

import pandas as pd
import pytest

from pvapp.backend.simulation.simulator import Simulator


def test_loaders_read_complete_configuration(complete_plant_dir):
    """This test verifies that loaders read complete configuration.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_site, load_pvsetup, load_arrays, and load_grid methods are called
    THEN: the assertions confirm that loaders read complete configuration
    """
    simulator = Simulator(complete_plant_dir)
    simulator.load_site()
    simulator.load_pvsetup()
    simulator.load_arrays()
    simulator.load_grid()
    assert simulator.site.name == "Ravenna Test Site"
    assert simulator.module is not None
    assert simulator.inverter == {"pdc0": 650.0}
    assert simulator.mount["type"] in {"FixedMount", "SingleAxisTrackerMount"}
    assert len(simulator.arrays) == 5
    assert simulator.grid is not None


def test_load_site_reports_missing_invalid_and_incomplete_files(tmp_path):
    """This test verifies that load site reports missing invalid and incomplete files.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_site method is called with missing, invalid, and incomplete site.json files
    THEN: the assertions confirm that load site reports missing invalid and incomplete files
    """
    simulator = Simulator(tmp_path)
    with pytest.raises(FileNotFoundError):
        simulator.load_site()

    (tmp_path / "site.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        simulator.load_site()

    (tmp_path / "site.json").write_text(json.dumps({"name": "incomplete"}), encoding="utf-8")
    with pytest.raises(KeyError, match="Missing site key"):
        simulator.load_site()


def test_load_arrays_uses_default_when_optional_file_is_missing(
    tmp_path, site_payload, plant_payload
):
    """This test verifies that load arrays uses default when optional file is missing.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_arrays method is called with a missing arrays.json file
    THEN: the assertions confirm that load arrays uses default when optional file is missing
    """
    (tmp_path / "site.json").write_text(json.dumps(site_payload), encoding="utf-8")
    (tmp_path / "plant.json").write_text(json.dumps(plant_payload), encoding="utf-8")
    simulator = Simulator(tmp_path)
    simulator.load_site()
    simulator.load_pvsetup()
    simulator.load_arrays()
    assert simulator.arrays == {"0": {"modules_per_string": 1, "strings_per_inverter": 1}}


def test_invalid_arrays_json_is_rejected(tmp_path):
    """This test verifies that invalid arrays json is rejected.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_arrays method is called with invalid arrays.json
    THEN: the assertions confirm that invalid arrays json is rejected
    """
    (tmp_path / "arrays.json").write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        Simulator(tmp_path).load_arrays()


def test_load_component_supports_custom_and_sam(monkeypatch, tmp_path):
    """This test verifies that load component supports custom and sam.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_component method is called with custom and sam components
    THEN: the assertions confirm that load component supports custom and sam
    """
    simulator = Simulator(tmp_path)
    simulator.pv_setup_data = {
        "module": {"origin": "Custom", "model": {"custom": 1}},
        "inverter": {"origin": "CECInv", "name": "Example"},
    }
    assert simulator.load_component("module") == {"custom": 1}

    monkeypatch.setattr(
        "pvapp.backend.simulation.simulator.retrieve_sam",
        lambda origin: pd.DataFrame({"Example": pd.Series({"pdc0": 1000})}),
    )
    inverter = simulator.load_component("inverter")
    assert inverter["pdc0"] == 1000


def test_load_component_rejects_bad_configuration(tmp_path):
    """This test verifies that load component rejects bad configuration.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the load_component method is called with missing or invalid configuration
    THEN: the assertions confirm that load component rejects bad configuration
    """
    simulator = Simulator(tmp_path)
    with pytest.raises(ValueError, match="not loaded"):
        simulator.load_component("module")
    simulator.pv_setup_data = {"module": {}, "inverter": {"origin": "cecinverter"}}
    with pytest.raises(KeyError, match="origin"):
        simulator.load_component("module")
    with pytest.raises(ValueError, match="not supported"):
        simulator.load_component("inverter")


def test_configure_pvsystem_builds_requested_array(complete_plant_dir):
    """This test verifies that configure pvsystem builds requested array.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the configure_pvsystem method is called with specific modules_per_string and strings
    THEN: the assertions confirm that configure pvsystem builds requested array
    """
    simulator = Simulator(complete_plant_dir)
    simulator.load_site()
    simulator.load_pvsetup()
    system = simulator.configure_pvsystem(modules_per_string=4, strings=3)
    array = system.getplant().arrays[0]
    assert array.modules_per_string == 4
    assert array.strings == 3


def test_configure_pvsystem_requires_loaded_setup(tmp_path):
    """This test verifies that configure pvsystem requires loaded setup.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the configure_pvsystem method is called without loading the setup
    THEN: the assertions confirm that configure pvsystem requires loaded setup
    """
    simulator = Simulator(tmp_path)
    with pytest.raises(ValueError, match="not loaded"):
        simulator.configure_pvsystem()
    simulator.pv_setup_data = {"name": "P"}
    simulator.mount = {"type": "FixedMount", "params": {}}
    with pytest.raises(ValueError, match="Module is not defined"):
        simulator.configure_pvsystem()


def test_init_times_preserves_custom_index_and_builds_timezone_default(
    complete_plant_dir,
):
    """This test verifies that init times preserves custom index and builds timezone default.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the _init_times method is called with a custom index and None
    THEN: the assertions confirm that init times preserves custom index and builds timezone default
    """
    simulator = Simulator(complete_plant_dir)
    custom = pd.date_range("2024-06-01", periods=2, freq="h", tz="UTC")
    simulator._init_times(custom)
    assert simulator.times is custom

    simulator.load_site()
    simulator._init_times(None)
    assert str(simulator.times.tz) == "Europe/Rome"
    assert simulator.times.name == "annual_01_03_24"


def test_simulate_validates_prerequisites(tmp_path):
    """This test verifies that simulate validates prerequisites.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the simulate method is called without a ModelChain or Site and times
    THEN: the assertions confirm that simulate validates prerequisites
    """
    simulator = Simulator(tmp_path)
    with pytest.raises(ValueError, match="ModelChain"):
        simulator.simulate(None)
    with pytest.raises(ValueError, match="Site or times"):
        simulator.simulate(SimpleNamespace(run_model=lambda _: None))


def test_build_simulation_orchestrates_all_arrays(monkeypatch, complete_plant_dir, result_times):
    """This test verifies that build simulation orchestrates all arrays.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the build_simulation method is called
    THEN: the assertions confirm that build simulation orchestrates all arrays
    """
    simulator = Simulator(complete_plant_dir)
    simulator.load_site()
    simulator.load_pvsetup()
    simulator.arrays = {
        "0": {"modules_per_string": 1, "strings_per_inverter": 2},
        "1": {"modules_per_string": 3, "strings_per_inverter": 4},
    }
    simulator.times = result_times
    simulator.grid = None
    configured = []

    def fake_configure(modules_per_string, strings):
        configured.append((modules_per_string, strings))
        return SimpleNamespace(getplant=lambda: object())

    def fake_chain(system, site):
        return SimpleNamespace(
            results=SimpleNamespace(ac=pd.Series([1.0, 2.0, 3.0], index=result_times))
        )

    monkeypatch.setattr(simulator, "configure_pvsystem", fake_configure)
    monkeypatch.setattr("pvapp.backend.simulation.simulator.BuildModelChain", fake_chain)
    monkeypatch.setattr(simulator, "simulate", lambda modelchain: None)

    assert simulator.build_simulation() is True
    assert configured == [(1, 2), (3, 4)]
    assert set(simulator.sims) == {"0", "1"}
    assert set(simulator.simresults.pvarrays) == {"0", "1"}


def test_merge_grid_adds_results_only_when_run_succeeds(tmp_path, monkeypatch, result_times):
    """This test verifies that merge grid adds results only when run succeeds.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the merge_grid method is called after a successful runnet
    THEN: the assertions confirm that merge grid adds results only when run succeeds
    """
    simulator = Simulator(tmp_path)
    grid_results = pd.DataFrame({"voltage": [1.0, 1.0, 1.0]}, index=result_times)
    simulator.grid = SimpleNamespace(
        net=object(), runnet=lambda **kwargs: ([], grid_results)
    )
    simulator.site = SimpleNamespace(name="Site")
    simulator.pv_setup_data = {"name": "Plant"}
    monkeypatch.setattr(
        simulator.simresults,
        "get_df_for_pandapower",
        lambda net: pd.DataFrame(index=result_times),
    )
    simulator.merge_grid()
    pd.testing.assert_frame_equal(simulator.simresults.grid, grid_results)


def test_save_results_writes_only_non_empty_results(tmp_path, result_times):
    """This test verifies that save results writes only non empty results.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the save_results method is called with empty and non-empty simulation results
    THEN: the assertions confirm that save results writes only non empty results
    """
    simulator = Simulator(tmp_path)
    simulator.save_results()
    assert not (tmp_path / "simulation.csv").exists()
    simulator.simresults.grid = pd.DataFrame({"value": [1, 2, 3]}, index=result_times)
    simulator.save_results()
    assert (tmp_path / "simulation.csv").exists()


def test_run_returns_false_on_load_error_and_true_for_success(tmp_path, monkeypatch):
    """This test verifies that run returns false on load error and true for success.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the run method is called with missing or mocked load methods
    THEN: the assertions confirm that run returns false on load error and true for success
    """
    simulator = Simulator(tmp_path)
    assert simulator.run() is False

    simulator = Simulator(tmp_path)
    for name in ("load_site", "load_pvsetup", "load_grid", "load_arrays"):
        monkeypatch.setattr(simulator, name, lambda: None)
    monkeypatch.setattr(simulator, "_init_times", lambda times: None)
    monkeypatch.setattr(simulator, "build_simulation", lambda: True)
    monkeypatch.setattr(simulator, "save_results", lambda: None)
    assert simulator.run() is True


def test_plant_names_are_safe_before_and_after_loading(complete_plant_dir):
    """This test verifies that plant names are safe before and after loading.

    GIVEN: a Simulator and temporary plant configuration for the scenario
    WHEN: the plant name is accessed before and after loading the site and pvsetup
    THEN: the assertions confirm that plant names are safe before and after loading
    """
    simulator = Simulator(complete_plant_dir)
    assert simulator._safe_plant_name() == "[<site?> : <plant?>]"
    with pytest.raises(AssertionError):
        _ = simulator.plant_name
    simulator.load_site()
    simulator.load_pvsetup()
    assert simulator.plant_name == "[Ravenna Test Site : Test Plant]"
