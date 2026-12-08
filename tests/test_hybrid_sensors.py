"""EX2-only BEV verification: hybrid/fuel and numeric TPMS entities are absent."""
from conftest import have_homeassistant, load
from run import skip


def test_ex2_fork_omits_hybrid_and_numeric_tire_sensors():
    if not have_homeassistant():
        skip("homeassistant not installed")
    sensor = load("sensor")
    assert not hasattr(sensor, "HYBRID_SPECS")
    assert not hasattr(sensor, "GeelyFuelRangeSensor")
    assert not hasattr(sensor, "GeelyCombinedRangeSensor")
    assert not hasattr(sensor, "GeelyTireSensor")
