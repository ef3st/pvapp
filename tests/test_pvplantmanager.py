import pytest
from pvlib.pvsystem import FixedMount, SingleAxisTrackerMount

from pvapp.backend.pvlib_plant_model.plant import PVSystemManager
from pvapp.backend.pvlib_plant_model.site import Site


@pytest.fixture(autouse=True)
def reset_plant_ids():
    PVSystemManager.plants_counter = 0
    yield
    PVSystemManager.plants_counter = 0


def test_automatic_ids():
    """This test verifies that automatic IDs are assigned correctly to PVSystemManager instances

    GIVEN: a PVSystemManager and component configuration for the scenario
    WHEN: multiple PVSystemManager instances are created, some with explicit IDs
    THEN: the assertions confirm that automatic ids works correctly and explicit ids are preserved
    """
    first = PVSystemManager(name="first")
    second = PVSystemManager(name="second")
    explicit = PVSystemManager(name="explicit", id=99)
    assert (first.id, second.id, explicit.id) == (0, 1, 99)


def test_site_wraps_pvlib_location():
    """This test verifies that the site wraps the pvlib location correctly.

    GIVEN: a PV system manager and component configuration for the scenario
    WHEN: a Site is defined
    THEN: the assertions confirm that site wraps pvlib location with the relevant attributes
    """
    site = Site("Ravenna", (44.36, 12.21), 5, "Europe/Rome")
    assert site.name == "Ravenna"
    assert site.latitude == pytest.approx(44.36)
    assert site.longitude == pytest.approx(12.21)
    assert site.altitude == 5
    assert str(site.tz) == "Europe/Rome"
    assert site.location is site.site


@pytest.mark.parametrize(
    ("mount_type", "params", "mount_class"),
    [
        ("FixedMount", {"surface_tilt": 30, "surface_azimuth": 180}, FixedMount),
        (
            "SingleAxisTrackerMount",
            {"axis_tilt": 0, "axis_azimuth": 180, "max_angle": 45},
            SingleAxisTrackerMount,
        ),
    ],
)
def test_set_pv_components_builds_mount(mount_type, params, mount_class):
    """This test verifies that set pv components builds mount.

    GIVEN: a PV system manager and component configuration for the scenario
    WHEN: the set_pv_components method is called with different mount types and parameters
    THEN: the assertions confirm that set pv components builds mount
    """
    manager = PVSystemManager(name="plant")
    manager.set_pv_components(
        module={"pdc0": 400},
        inverter={"pdc0": 650},
        mount_type=mount_type,
        params=params,
        modules_per_string=5,
        strings=2,
    )
    system = manager.getplant()
    assert system is not None
    assert isinstance(system.arrays[0].mount, mount_class)
    assert system.arrays[0].modules_per_string == 5
    assert system.arrays[0].strings == 2


def test_existing_system_is_not_overwritten():
    """This test verifies that the existing system is not overwritten.

    GIVEN: a PV system manager and component configuration for the scenario
    WHEN: the set_pv_components method is called multiple times
    THEN: the assertions confirm that existing system is not overwritten
    """
    manager = PVSystemManager(name="plant")
    manager.set_pv_components(mount_type="FixedMount")
    original = manager.system
    manager.set_pv_components(mount_type="SingleAxisTrackerMount")
    assert manager.system is original


def test_delete_resets_configured_system():
    """This tests verifies if delete resets configured system.

    GIVEN: a PV system manager and component configuration for the scenario
    WHEN: the delete method is called
    THEN: the assertions confirm that delete resets configured system
    """
    manager = PVSystemManager(name="plant")
    assert manager.getplant() is None
    manager.set_pv_components(mount_type="FixedMount")
    manager.delete_inplant()
    assert manager.system is None
    assert manager.getplant() is None

