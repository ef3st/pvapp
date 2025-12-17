# =========================================================
#                          ADD PLANT WIZARD
# =========================================================
"""Streamlit wizard for adding a new PV plant.

Description
-----------
Guided flow to define:
1) Site metadata (name/address/region/city)
2) Location (coordinates, altitude, timezone)
3) PV module (from SAM DB or custom)
4) Inverter (from SAM DB / PVWatts or custom)
5) Mount type and parameters
6) Save (and optionally run a simulation)

State keys used
---------------
- ``st.session_state.plant_step``: int in ``[0..5]``
- ``st.session_state.new_plant``: ``{"site": dict, "plant": dict}``
- ``st.session_state.adding_plant``: bool

Notes
-----
- Strings/comments are in English per your guidelines.
- The UI behavior is preserved; changes are limited to
  documentation, comments and small robustness fixes.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple, Optional, List

import json
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit_antd_components as sac
import pydeck as pdk
from geopy.geocoders import Nominatim
import geopy.exc as geoExept
from pvlib.pvsystem import retrieve_sam

from backend.simulation import Simulator
from gui.utils.plots import pv3d


# ---------------------------------------------------------
#                        CONSTANTS
# ---------------------------------------------------------

#: Ordered list of wizard steps; index in this list is stored in
#: ``st.session_state.plant_step``.
STEPS: List[str] = [
    "site",
    "location",
    "module",
    "inverter",
    "mount",
    "save",
]

#: Mapping from step name to the top‑level key in
#: ``st.session_state.new_plant`` to be updated at that step.
JSON_KEYS_PER_STEP: Dict[str, str] = {
    "site": "site",
    "location": "site",  # location information is stored inside site
    "module": "plant",
    "inverter": "plant",
    "mount": "plant",
    "save": "",
}


# ---------------------------------------------------------
#                        HELPERS
# ---------------------------------------------------------


def _init_adder() -> None:
    """Initialize wizard‑related keys in ``st.session_state``.

    This function is idempotent and can be called multiple times.

    It ensures the following keys exist:

    - ``plant_step``: current integer step index (default ``0``)
    - ``new_plant``: structured dict with ``"site"`` and ``"plant"``
    - ``adding_plant``: bool flag marking that the wizard is active
    """

    st.session_state.setdefault("plant_step", 0)
    st.session_state.setdefault("new_plant", {"site": {}, "plant": {}})
    st.session_state.setdefault("adding_plant", True)


def _geocode_address(
    address: str,
    city: str,
    district: str,
) -> Tuple[Optional[float], Optional[float]]:
    """Geocode an address using Nominatim.

    Parameters
    ----------
    address:
        Street and number.
    city:
        City name (e.g. "Ravenna").
    district:
        District/Province code (e.g. "RA").

    Returns
    -------
    (lat, lon): tuple[Optional[float], Optional[float]]
        Latitude and longitude if found, otherwise ``(None, None)``.
    """

    locator = Nominatim(user_agent="pv_plant_app")
    try:
        location = locator.geocode(f"{address}, {city} ({district}), Italy")
        if location:
            return float(location.latitude), float(location.longitude)
    except geoExept.GeocoderTimedOut:
        st.warning("Geocoding timed out. Please try again.")
    except Exception as e:  # pragma: no cover - defensive
        st.warning(f"Geocoding error: {e}")
    return None, None


def _navigation_buttons(
    *,
    enable_back: bool = True,
    enable_next: bool = True,
    updated_dict: Optional[Dict[str, Any]] = None,
    can_advance: bool = False,
    stop_message: Optional[str] = None,
) -> None:
    """Render the navigation bar (Exit / Back / Next) for each step.

    Parameters
    ----------
    enable_back:
        Whether to show the **Back** button. On the first step this
        is usually disabled.
    enable_next:
        Whether to show the **Next** button. (Currently only used
        for clarity; all calls keep it ``True``.)
    updated_dict:
        Dictionary with the data collected in the current step.
        When **Next** is pressed and ``can_advance`` is true, this
        dictionary is merged into ``st.session_state.new_plant``
        under the appropriate key defined in :data:`JSON_KEYS_PER_STEP`.
    can_advance:
        If ``False``, pressing **Next** only raises an alert and the
        wizard does not progress.
    stop_message:
        Optional message displayed when **Next** is pressed but
        ``can_advance`` is ``False``.
    """

    if updated_dict is None:
        updated_dict = {}

    col1, col2, col3 = st.columns(3)
    current_step = st.session_state["plant_step"]
    step_label = STEPS[current_step]

    # Left: Exit button resets the wizard
    with col1:
        exit_button()

    # Middle: Back button (if allowed)
    with col2:
        if enable_back and current_step >= 1:
            if st.button("🔙 Back", key=f"{step_label}_back"):
                st.session_state.plant_step = current_step - 1
                st.rerun()

    # Right: Next button (if allowed)
    with col3:
        if enable_next and st.button("⏩ Next", key=f"{step_label}_next"):
            if not can_advance:
                # User attempted to go forward but fields are incomplete
                sac.alert(
                    stop_message or "Please complete all required fields.",
                    icon=sac.BsIcon("info-lg"),
                    variant="outline",
                    color="warning",
                )
                return

            # Persist step data into the proper section of new_plant
            json_key = JSON_KEYS_PER_STEP.get(step_label, "")
            if json_key:
                st.session_state["new_plant"][json_key].update(updated_dict)

            # Move to next step
            st.session_state.plant_step = current_step + 1
            st.rerun()


# ---------------------------------------------------------
#                   DATA LOADING
# ---------------------------------------------------------


def load_sites_df(base_path: Path = Path("data/")) -> pd.DataFrame:
    """Load all ``site.json`` files from subfolders into a DataFrame.

    The directory structure is assumed to be::

        data/
          0/site.json
          1/site.json
          ...

    Parameters
    ----------
    base_path:
        Root path containing numeric subfolders with ``site.json``.

    Returns
    -------
    pandas.DataFrame
        DataFrame indexed by ``id`` with columns::

            ["name", "address", "city", "lat", "lon",
             "altitude", "tz"]

        If no valid sites are found, a single placeholder row is
        returned to avoid empty‑selection issues in the UI.
    """

    rows: List[Dict[str, Any]] = []

    for folder in sorted(base_path.iterdir()):
        if folder.is_dir() and folder.name.isdigit():
            site_path = folder / "site.json"
            if site_path.exists():
                try:
                    with site_path.open(encoding="utf-8") as f:
                        site = json.load(f)
                    rows.append(
                        {
                            "id": int(folder.name),
                            "name": site.get("name"),
                            "address": site.get("address"),
                            "city": site.get("city"),
                            "lat": site.get("coordinates", {}).get("lat"),
                            "lon": site.get("coordinates", {}).get("lon"),
                            "altitude": site.get("altitude"),
                            "tz": site.get("tz"),
                        }
                    )
                except Exception as e:  # pragma: no cover - diagnostic
                    print(f"Error in file {folder}/site.json: {e}")

    # If no sites are present, create a placeholder row so that the
    # selectbox has at least one empty option and the app does not crash.
    if not rows:
        rows.append(
            {
                "id": -1,
                "name": "",
                "address": "",
                "city": "",
                "lat": 0.0,
                "lon": 0.0,
                "altitude": 0.0,
                "tz": "",
            }
        )

    df = pd.DataFrame(rows).set_index("id").sort_index()
    return df


# ---------------------------------------------------------
#                     SAVE ACTIONS
# ---------------------------------------------------------


def save_plant(path: Path = Path("data/")) -> None:
    """Persist current plant definition to disk.

    This writes two JSON files into a new numeric subfolder::

        <path>/<next_id>/site.json
        <path>/<next_id>/plant.json

    The ``next_id`` is chosen as ``max(existing_ids) + 1`` or ``0`` if
    no folders exist yet. After saving, the wizard state is reset.

    Parameters
    ----------
    path:
        Root data folder where plant folders should be created.

    Raises
    ------
    ValueError
        If site or plant data are missing.
    """

    st.session_state.adding_plant = False
    site = st.session_state.new_plant.get("site", {})
    plant = st.session_state.new_plant.get("plant", {})

    if not site or not plant:
        raise ValueError("Site or plant data are missing. Cannot save.")

    existing_ids = [
        int(f.name) for f in path.iterdir() if f.is_dir() and f.name.isdigit()
    ]
    next_id = max(existing_ids) + 1 if existing_ids else 0

    folder = path / str(next_id)
    folder.mkdir(parents=True, exist_ok=True)

    # ---- Write site.json ----
    (folder / "site.json").write_text(json.dumps(site, indent=4), encoding="utf-8")

    # ---- Write plant.json ----
    (folder / "plant.json").write_text(json.dumps(plant, indent=4), encoding="utf-8")

    # Reset wizard state
    st.session_state.plant_step = 0
    st.session_state.new_plant = {"site": {}, "plant": {}}
    st.session_state.adding_plant = False
    st.success(f"✅ New plant saved to {folder}.")
    st.rerun()


def exit_button() -> None:
    """Render a small **Exit** button that resets wizard state.

    This helper is used in the navigation bar of each step.
    """

    if st.button("❌ Exit", key="exit"):
        st.session_state.plant_step = 0
        st.session_state.new_plant = {"site": {}, "plant": {}}
        st.session_state.adding_plant = False
        st.rerun()


def save_and_simulate(path: Path = Path("data/")) -> None:
    """Save the plant and immediately run a simulation.

    The plant is saved in the same way as :func:`save_plant`, then a
    :class:`backend.simulation.Simulator` is instantiated on the new
    folder and ``run()`` is called.

    Any simulation error is caught and reported as a warning without
    stopping the app.

    Parameters
    ----------
    path:
        Root data folder where plant folders should be created.
    """

    st.session_state.adding_plant = False
    site = st.session_state.new_plant.get("site", {})
    plant = st.session_state.new_plant.get("plant", {})

    if not site or not plant:
        st.error("Site or plant data are missing. Cannot save & simulate.")
        return

    existing_ids = [
        int(f.name) for f in path.iterdir() if f.is_dir() and f.name.isdigit()
    ]
    next_id = max(existing_ids) + 1 if existing_ids else 0

    folder = path / str(next_id)
    folder.mkdir(parents=True, exist_ok=True)

    (folder / "site.json").write_text(json.dumps(site, indent=4), encoding="utf-8")
    (folder / "plant.json").write_text(json.dumps(plant, indent=4), encoding="utf-8")

    st.success(f"🌩️ Saved in {folder}. Running simulation…")
    try:
        Simulator(folder).run()
        st.success("✅ Simulation completed.")
    except Exception as e:  # pragma: no cover - runtime diagnostics
        st.warning(f"Simulation failed: {e}")

    st.session_state.plant_step = 0
    st.session_state.new_plant = {"site": {}, "plant": {}}
    st.session_state.adding_plant = False
    st.rerun()


# ---------------------------------------------------------
#                          STEPS
# ---------------------------------------------------------


def step_site() -> None:
    """Step 0 — Site metadata (name, address, city, district).

    Behaviour
    ---------
    - Loads available sites from :func:`load_sites_df`.
    - Allows the user to pick an existing site or specify a new one
      via the "Other" option.
    - Pre‑populates fields using either the selected site data or
      previously entered values stored in ``new_plant['site']``.
    - On **Next**, updates ``new_plant['site']`` with the new values.
    """

    df = load_sites_df()

    with open(
        "src/pvapp/gui/pages/plants/add_plant/districts.json", encoding="utf-8"
    ) as f:
        districts_json = json.load(f)
    districts = list(districts_json.keys())

    plant_state: Dict[str, Dict[str, Any]] = st.session_state.new_plant

    # Build the list of site names for the selectbox
    sites: List[str] = [""] + df["name"].dropna().unique().tolist() + ["Other"]

    # Default selected value: use stored site name, or "Other" if not in the list
    default_name = plant_state["site"].get("name", "")
    if default_name not in sites:
        default_name = "Other"

    name = st.selectbox("📝 Site Name", sites, index=sites.index(default_name))

    # If the user chooses "Other", show a free text field
    if name == "Other":
        name = st.text_input("🚧 New Name", value=plant_state["site"].get("name", ""))

    # Determine default values for address, city and district
    if name in ["", "Other"]:
        default_address = plant_state["site"].get("address", "")
        default_city = plant_state["site"].get("city", "")
        default_district = plant_state["site"].get("district", "RA")
        default_district_index = (
            districts.index(default_district) if default_district in districts else 0
        )
    else:
        # Existing site selected: pull its data from the DataFrame
        default_address_series = df.loc[df["name"] == name, "address"].dropna().unique()
        default_address = (
            default_address_series[0] if len(default_address_series) > 0 else ""
        )

        default_city_series = df.loc[df["name"] == name, "city"].dropna().unique()
        default_city = default_city_series[0] if len(default_city_series) > 0 else ""

        # Fallback to first district if we cannot infer it
        default_district_index = 0

    col1, col2 = st.columns(2)
    address = col1.text_input("🏠 Address", value=default_address)
    city = col2.text_input("🏙️ City (e.g., Ravenna)", value=default_city)
    district = st.selectbox(
        "🗺️ District/Province", districts, index=default_district_index
    )

    st.markdown("---")

    if name and address and city:
        can_advance = True
        message: Optional[str] = None
    else:
        can_advance = False
        message = "Please provide name, address, and city."

    new_site = {
        "name": name,
        "address": address,
        "city": city,
        "district": district,
    }

    _navigation_buttons(
        enable_back=False,
        enable_next=True,
        can_advance=can_advance,
        updated_dict=new_site,
        stop_message=message,
    )


def step_location() -> None:
    """Step 1 — Location: coordinates, altitude, timezone and map preview.

    The function attempts to auto‑geocode the address stored in
    ``new_plant['site']``. If geocoding fails, it falls back to a
    default location and lets the user manually adjust the values.
    """

    plant_state = st.session_state.new_plant
    site = plant_state.get("site", {})

    # --- Initial guess for coordinates using geocoding ---
    lat: Optional[float]
    lon: Optional[float]
    lat = lon = None

    if site.get("address") and site.get("city") and site.get("district"):
        try:
            lat, lon = _geocode_address(site["address"], site["city"], site["district"])
        except geoExept.GeocoderUnavailable:
            # Fallback: use a generic location (Bologna)
            lat, lon = 44.5075, 11.3514
        except geoExept.GeocoderQuotaExceeded:
            sac.alert(
                "Geo coordinates are not available",
                description="*1 request per second is available. Press buttons slower*",
                variant="outline",
                color="warning",
                icon="exclamation-triangle",
            )
            lat, lon = 44.5075, 11.3514
    else:
        # If for some reason we don't have a complete address, still
        # provide a reasonable default location.
        lat, lon = 44.5075, 11.3514

    st.text("🗺️ Coordinates")
    lat_col, lon_col = st.columns(2)
    lat_val = lat_col.number_input("Latitude", value=float(lat), format="%.4f")
    lon_val = lon_col.number_input("Longitude", value=float(lon), format="%.4f")

    col1, col2 = st.columns(2)
    altitude = col1.number_input("🗻 Altitude (m)", value=0, min_value=0)
    tz = col2.text_input("🕐 Time Zone", value="Europe/Rome")

    # Simple map preview with a red dot on the selected coordinates
    df = pd.DataFrame([{"lat": lat_val, "lon": lon_val}])
    view = pdk.ViewState(latitude=lat_val, longitude=lon_val, zoom=12)
    layer = pdk.Layer(
        "ScatterplotLayer",
        data=df,
        get_position="[lon, lat]",
        get_color="[255, 0, 0, 160]",
        get_radius=200,
    )
    st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view))

    st.markdown("---")

    if lat_val and lon_val and altitude >= 0 and tz:
        can_advance = True
        message = None
    else:
        can_advance = False
        message = "Complete all fields"

    new_site = {
        "coordinates": {"lat": lat_val, "lon": lon_val},
        "altitude": altitude,
        "tz": tz,
    }

    _navigation_buttons(
        enable_back=True,
        enable_next=True,
        can_advance=can_advance,
        updated_dict=new_site,
        stop_message=message,
    )


def step_module() -> None:
    """Step 2 — Select a PV module (SAM DB or custom).

    Two main modes are available:

    - **CECMod / SandiaMod**: a module is selected from the SAM
      database via :func:`pvlib.pvsystem.retrieve_sam`.
    - **pvwatts / Custom**: a minimal custom definition is provided
      via ``pdc0`` and temperature coefficient ``gamma``.
    """

    st.markdown("⚡ **Module**")
    origin = st.selectbox("Origin", ["CECMod", "SandiaMod", "pvwatts", "Custom"])

    model: Dict[str, Any] = {}
    name: str = ""
    can_advance = True
    message: Optional[str] = None

    if origin in ["CECMod", "SandiaMod"]:
        # Fetch full module database and let user choose a column/name
        modules = retrieve_sam(origin)
        name = st.selectbox("Model", list(modules.columns))
        st.code(modules[name], language="json")

        if not name:
            can_advance = False
            message = "Select a module model"
    else:
        # Minimal custom definition for pvwatts/custom modes
        name = st.text_input("Custom Module Name")
        pdc0 = st.number_input("pdc0 (W)", min_value=0.0)
        gamma = st.number_input("γ_pdc (%/C)", min_value=0.0)
        model = {"pdc0": pdc0, "gamma": gamma}

        if not name or pdc0 <= 0.0 or gamma <= 0.0:
            can_advance = False
            message = "Check all custom module fields"

    new_module = {
        "module": {
            "origin": origin,
            "name": name,
            "model": model,
            "dc_model": {"CECMod": "cec", "SandiaMod": "sapm"}.get(origin, "pvwatts"),
        }
    }

    _navigation_buttons(
        enable_back=True,
        enable_next=True,
        can_advance=can_advance,
        updated_dict=new_module,
        stop_message=message,
    )


def step_inverter() -> None:
    """Step 3 — Select an inverter (SAM DB, PVWatts, or custom).

    Modes
    -----
    - **cecinverter**: full inverter parameters from SAM database.
    - **pvwatts / Custom**: minimal definition with ``pdc0`` only.

    Notes
    -----
    The *cecinverter* mode is currently labelled with a warning in the
    UI as "cannot be simulated"; behaviour is kept unchanged here.
    """

    st.markdown("🔌 **Inverter**")
    origin = st.selectbox("Origin", ["cecinverter", "pvwatts", "Custom"])

    model: Dict[str, Any] = {}
    name: str = ""
    can_advance = True
    message: Optional[str] = None

    if origin == "cecinverter":
        inverters = retrieve_sam(origin)
        name = st.selectbox("Model", list(inverters.columns))
        st.code(inverters[name], language="json")
        st.warning("⚠️ THIS INVERTER CANNOT BE SIMULATED⚠️")

        if not name:
            can_advance = False
            message = "Select an inverter model"
    else:
        name = st.text_input("Custom Inverter Name")
        pdc0 = st.number_input("pdc0 (W)", min_value=0.0)
        model = {"pdc0": pdc0}

        if not name or pdc0 <= 0.0:
            can_advance = False
            message = "Check all custom inverter fields"

    new_inverter = {
        "inverter": {
            "origin": origin,
            "name": name,
            "model": model,
            "ac_model": "cec" if origin == "cecinverter" else "pvwatts",
        }
    }

    _navigation_buttons(
        enable_back=True,
        enable_next=True,
        can_advance=can_advance,
        updated_dict=new_inverter,
        stop_message=message,
    )


def step_mount() -> None:
    """Step 4 — Select mount type and parameters.

    The mount definition is stored under ``new_plant['plant']['mount']`` as::

        {
          "type": <str>,
          "params": { ... }
        }

    Currently supported types
    -------------------------
    - ``FixedMount``
    - ``SingleAxisTrackerMount``
    - ``ValidatedMount``
    - ``DevelopementMount``

    For trackers, additional parameters (``max_angle``,
    ``cross_axis_tilt``, ``gcr``, ``backtrack``) are collected.
    A small 3D preview is rendered via :func:`pv3d`.
    """

    st.markdown("⚠️ **Mount**")
    mount_type = st.selectbox(
        "Select Mount Type",
        [
            "SingleAxisTrackerMount",
            "FixedMount",
            "ValidatedMount",
            "DevelopementMount",
        ],
    )

    params: Dict[str, Any] = {}

    # Fixed‑tilt case: only surface tilt and azimuth
    if mount_type == "FixedMount":
        left_col, right_col = st.columns(2)
        tilt = left_col.number_input("Tilt", value=30)
        azimuth = right_col.number_input("Azimuth", value=180)
        params["surface_tilt"] = tilt
        params["surface_azimuth"] = azimuth
    else:
        # Single‑axis or custom tracker‑like mounts
        l_col, c_col = st.columns(2)
        r_col, rr_col = st.columns(2)

        tilt = l_col.number_input("Tilt", value=30)
        params["axis_tilt"] = tilt

        azimuth = c_col.number_input("Azimuth", value=180)
        params["axis_azimuth"] = azimuth

        max_angle = r_col.number_input(
            "Max Angle inclination", value=45.0, min_value=0.0, max_value=90.0
        )
        params["max_angle"] = max_angle

        cross_axis_tilt = rr_col.number_input(
            "Surface angle", value=0.0, min_value=0.0, max_value=90.0
        )
        params["cross_axis_tilt"] = cross_axis_tilt

        gcr = st.number_input(
            "Ground Coverage Ratio", value=0.35, min_value=0.0, max_value=1.0
        )
        params["gcr"] = gcr

        backtrack = st.checkbox("Avoid shadings (backtrack)", value=False)
        params["backtrack"] = backtrack

    # Simple 3D visualisation of the chosen tilt/azimuth
    pv3d(tilt, azimuth)

    new_mount = {"mount": {"type": mount_type, "params": params}}

    _navigation_buttons(
        enable_back=True,
        enable_next=True,
        can_advance=True,
        updated_dict=new_mount,
    )


# =========================================================
#                       RENDER
# =========================================================


@st.fragment
def render() -> None:
    """Main entry point: render the wizard.

    This function:

    1. Ensures the wizard state is initialized.
    2. Shows the stepper bar (via :func:`steps`).
    3. Dispatches rendering to the appropriate step function.
    """

    sac.alert(
        "New Plant",
        color="white",
        variant="text",
        radius=0,
        icon=sac.BsIcon("building-add", color="teal"),
        size=40,
    )

    _init_adder()
    step_index = st.session_state.plant_step

    # Render the horizontal stepper bar
    steps()

    # Dispatch to the proper step UI
    if step_index == 0:
        step_site()
    elif step_index == 1:
        step_location()
    elif step_index == 2:
        step_module()
    elif step_index == 3:
        step_inverter()
    elif step_index == 4:
        step_mount()
    elif step_index == 5:
        # Final recap and save options
        plant_state = st.session_state.new_plant

        st.markdown("### 🧾 Recap")
        st.markdown("🏢 **Site**")
        st.json(plant_state["site"])

        st.markdown("🧰 **Plant**")
        name = st.text_input("Give a name to this plant", value="New Plant")
        plant_state["plant"]["name"] = name
        st.json(plant_state["plant"])

        col1, col2, col3 = st.columns(3)
        if col1.button("✅ Save Plant"):
            save_plant()
        with col2:
            exit_button()
        if col3.button("🌩️ Save and Simulate"):
            save_and_simulate()


def steps() -> None:
    """Render the horizontal stepper bar.

    The stepper shows progress through the wizard and small subtitles
    extracted from the current ``new_plant`` state (site name, module
    name, etc.).
    """

    import re

    icons = [
        "building",
        "crosshair",
        "battery-charging",
        "plug-fill",
        "brightness-alt-high",
        "floppy",
    ]

    # By default all steps are disabled; only the current is enabled
    disableds: List[Tuple[bool, Optional[str]]] = [(True, None) for _ in range(6)]
    current_step = st.session_state.plant_step
    disableds[current_step] = (False, icons[current_step])

    subtitles: List[Optional[str]] = [None for _ in range(6)]
    plant_state = st.session_state.new_plant

    # --- Build subtitles from current state (site/module/inverter/mount) ---
    site = plant_state.get("site", {})
    if site:
        if "name" in site:
            subtitles[0] = f"\n {site['name']}"
        if "coordinates" in site:
            coords = site["coordinates"]
            subtitles[1] = f"\n({coords.get('lat')}, {coords.get('lon')})"

    plant = plant_state.get("plant", {})
    if plant:
        if "module" in plant:
            subtitles[2] = f"\n{plant['module']['name']}".replace("_", " ")
        if "inverter" in plant:
            subtitles[3] = f"\n{plant['inverter']['name']}".replace("_", " ")
        if "mount" in plant:
            subtitles[4] = re.sub(
                r"(?<!^)(?=[A-Z])",
                " ",
                f"\n{plant['mount']['type']}",
            )

    sac.steps(
        items=[
            sac.StepsItem(
                title="Site",
                disabled=disableds[0][0],
                icon=disableds[0][1],
                subtitle=subtitles[0],
            ),
            sac.StepsItem(
                title="Location",
                disabled=disableds[1][0],
                icon=disableds[1][1],
                subtitle=subtitles[1],
            ),
            sac.StepsItem(
                title="Module",
                disabled=disableds[2][0],
                icon=disableds[2][1],
                subtitle=subtitles[2],
            ),
            sac.StepsItem(
                title="Inverter",
                disabled=disableds[3][0],
                icon=disableds[3][1],
                subtitle=subtitles[3],
            ),
            sac.StepsItem(
                title="Mount",
                disabled=disableds[4][0],
                icon=disableds[4][1],
                subtitle=subtitles[4],
            ),
            sac.StepsItem(
                title="Save",
                disabled=disableds[5][0],
                icon=disableds[5][1],
                description=subtitles[5],
            ),
        ],
        placement="vertical",
        index=current_step,
        dot=False,
        direction="horizontal",
    )
