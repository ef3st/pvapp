import pandas as pd

from pvapp.analysis.plantanalyser import PlantAnalyser


def _write_simulation(folder):
    frame = pd.DataFrame(
        {
            "timestamp": ["2024-01-15T12:00:00Z", "2024-04-15T12:00:00Z", "2024-07-15T12:00:00Z"],
            "0_ac_p_mp": [10.0, 20.0, 30.0],
            "0_status": ["ok", "ok", "ok"],
            "2_ac_p_mp": [1.0, 2.0, 3.0],
            "('res_bus', 'vm_pu', 0)": [1.0, 0.99, 1.01],
            "('res_sgen', 'p_mw', 2)": [0.1, 0.2, 0.3],
            "malformed": [7, 8, 9],
        }
    )
    frame.to_csv(folder / "simulation.csv", index=False)


def test_missing_file_produces_empty_views(tmp_path, monkeypatch):
    """this test verifies that missing file produces empty views to avoid errors in analysis execution

    GIVEN: a temporary simulation dataset configured for the scenario
    WHEN: the PlantAnalyser is initialized with a missing simulation.csv file
    THEN: the assertions confirm that missing file produces empty views
    """
    errors = []
    monkeypatch.setattr("pvapp.analysis.plantanalyser.st.error", errors.append)
    analyser = PlantAnalyser(tmp_path)
    assert analyser.data is None
    assert analyser.grid.empty
    assert analyser.arrays == {}
    assert errors


def test_loads_splits_grid_arrays(tmp_path):
    """this test verifies that the PlantAnalyser loads and splits grid arrays correctly in particular for the seasonal report

    GIVEN: a temporary simulation dataset configured for the scenario
    WHEN: the PlantAnalyser is initialized with the simulation data
    THEN: the assertions confirm that loads splits grid arrays
    """
    _write_simulation(tmp_path)
    analyser = PlantAnalyser(tmp_path)
    assert analyser.data.index.tz is not None
    assert analyser.array_ids == [0, 2]
    assert list(analyser.get_array(0).columns) == ["ac_p_mp", "status"]
    assert list(analyser.grid.columns) == [
        "('res_bus', 'vm_pu', 0)",
        "('res_sgen', 'p_mw', 2)",
    ]


def test_filter_grid_accepts_prefixed_unprefixed_elements(tmp_path):
    """the test verifies that filter_grid method accepts prefixed unprefixed elements.

    GIVEN: a temporary simulation dataset configured for the scenario
    WHEN: PlantAnalyser.filter_grid is called with prefixed and unprefixed elements
    THEN: the assertions confirm that filter_grid accepts prefixed unprefixed elements
    """
    _write_simulation(tmp_path)
    analyser = PlantAnalyser(tmp_path)
    bus = analyser.filter_grid(elements=["bus"], indices=[0])
    sgen = analyser.filter_grid(elements=["res_sgen"], indices=[2])
    assert list(bus.columns) == ["vm_pu"]
    assert bus.iloc[1, 0] == 0.99
    assert list(sgen.columns) == ["p_mw"]


def test_periodic_report_computes_seasonal_sum_and_mean(tmp_path):
    """this test verifies that the periodic report computes seasonal sum and mean correctly

    GIVEN: a temporary simulation dataset configured for the scenario
    WHEN: PlantAnalyser.periodic_report is called for a specific array
    THEN: the assertions confirm that periodic report computes seasonal sum and mean
    """
    _write_simulation(tmp_path)
    report = PlantAnalyser(tmp_path).periodic_report(array=0)
    annual_sum = report.query("season == 'annual' and variable == 'ac_p_mp' and stat == 'sum'")
    annual_mean = report.query("season == 'annual' and variable == 'ac_p_mp' and stat == 'mean'")
    assert annual_sum.iloc[0]["value"] == 60.0
    assert annual_mean.iloc[0]["value"] == 20.0


def test_unknown_array_returns_empty_numeric_frame(tmp_path):
    """this test verifies that unknown array returns empty numeric frame to avoid errors in analysis execution

    GIVEN: a temporary simulation dataset configured for the scenario
    WHEN: PlantAnalyser.numeric_dataframe is called with an unknown array
    THEN: the assertions confirm that unknown array returns empty numeric frame
    """
    _write_simulation(tmp_path)
    analyser = PlantAnalyser(tmp_path)
    assert analyser.numeric_dataframe(array=999).empty
    assert analyser.get_array(999).empty
