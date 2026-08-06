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
    first = PVSystemManager(name="first")
    second = PVSystemManager(name="second")
    explicit = PVSystemManager(name="explicit", id=99)
    assert (first.id, second.id, explicit.id) == (0, 1, 99)


def test_site_wraps_pvlib_location():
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
    manager = PVSystemManager(name="plant")
    manager.set_pv_components(mount_type="FixedMount")
    original = manager.system
    manager.set_pv_components(mount_type="SingleAxisTrackerMount")
    assert manager.system is original


def test_delete_resets_configured_system():
    manager = PVSystemManager(name="plant")
    assert manager.getplant() is None
    manager.set_pv_components(mount_type="FixedMount")
    manager.delete_inplant()
    assert manager.system is None
    assert manager.getplant() is None

