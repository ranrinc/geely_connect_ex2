"""A VIN named in another case than the one held here is left out of error
text, the log and the diagnostics report as the VIN itself is.

Setup takes a VIN that differs only in letter case for the same car, and a
re-authentication keeps the entry's spelling (#126), so a gateway can name
the car in a spelling no copy held here has. Whoever holds a VIN marks it
(api.AnyCase), hide_values matches a marked one in any case, and
_shorten_vin shortens a VIN in any case. Each path is driven through the
real code that words the text: the clients, the setup flow, the report.
"""
import asyncio
import datetime
import json
from types import MappingProxyType

from conftest import FAKE_VIN, have_homeassistant, load
from run import skip

api = load("api")

# Invented, 17 characters, with letters among its last four so that the
# shortened form shows the case it stood in.
VIN = "TESTVIN000000ABCD"
# FAKE_VIN as a gateway might write it back.
LOWER = FAKE_VIN.lower()


def _spellings(vin):
    """`vin` in other cases: all lower, and lower for its first half only."""
    half = len(vin) // 2
    return (vin.lower(), vin[:half].lower() + vin[half:])


def test_a_marked_vin_is_hidden_in_any_case_with_or_without_an_address():
    """An address's case-blind match runs only in a text with an @ in it; a
    VIN's runs in every text."""
    for said in _spellings(VIN):
        for text in (f"vehicle {said} is unknown",
                     f"vehicle {said} is not bound to owner@example.invalid"):
            out = api.hide_values(text, [api.AnyCase(VIN)])
            assert out == text.replace(said, api._mask(said)), (text, out)
            assert len(out) == len(text), out


def test_a_vin_nobody_marked_is_matched_as_it_stands_only():
    """The mark is what makes the match case-blind: a token or an id in
    another case is another value."""
    text = f"vehicle {VIN.lower()} is unknown"
    assert api.hide_values(text, [VIN]) == text
    assert api.hide_values(f"vehicle {VIN}", [VIN]) == f"vehicle {api._mask(VIN)}"


def test_a_plain_copy_beside_the_marked_one_leaves_the_mark_in_force():
    """The report holds the entry's VIN plain, under its key, and marked."""
    text = f"vehicle {VIN.lower()} is unknown"
    for values in ([VIN, api.AnyCase(VIN)], [api.AnyCase(VIN), VIN]):
        assert VIN.lower() not in api.hide_values(text, values), values


def test_a_marked_value_too_short_to_tell_from_a_word_is_left():
    assert api.hide_values("id abc12 here", [api.AnyCase("ABC12")]) == "id abc12 here"


def test_a_marked_vin_goes_in_its_place_in_the_order():
    """Longest first: a longer value holding the VIN is taken out whole, and
    the VIN in another case beside it as well."""
    session = f"{VIN}-session-01"
    text = f"{session} for {VIN.lower()}"
    assert api.hide_values(text, [api.AnyCase(VIN), session]) == \
        f"{api._mask(session)} for {api._mask(VIN)}"


def test_the_vin_is_shortened_in_any_case_and_as_it_stands():
    assert api._shorten_vin(f"car {VIN.lower()} busy, {VIN} too", VIN) == \
        "car ...abcd busy, ...ABCD too"
    assert api._shorten_vin(None, VIN) is None
    assert api._shorten_vin(f"car {VIN}", "") == f"car {VIN}"


def test_the_original_platform_shortens_the_vin_a_refusal_names_in_another_case():
    """The refusal's message is the press's error, and the trail's note."""
    import test_api_client as tac
    a = tac._client_with_jwt()
    tac._scripted_mtls(a, [{"code": "8070", "success": False,
                            "message": f"vehicle {LOWER} is busy"}])
    try:
        a.control("RDL", [{"key": "door", "value": "all"}])
    except api.GeelyControlError as e:
        assert e.message == f"vehicle ...{LOWER[-4:]} is busy", e.message
    else:
        raise AssertionError("a refusal was taken as accepted")
    note = a.command_trail[-1]
    assert note["code"] == "8070" and "is busy" in note["message"], note
    assert LOWER not in json.dumps(note).lower(), note


def test_the_trail_shortens_the_vin_in_any_case():
    import test_api_client as tac
    a = tac._client(vin=VIN)
    for said in _spellings(VIN):
        assert a._note_text(f"reset for {said}") == f"reset for ...{said[-4:]}", said


def test_the_report_masks_the_entry_s_vin_in_another_case():
    """On the original platform the entry's copy is the only one the report
    holds: that client shortens its VIN rather than hiding it, and text
    raised outside a client was never scrubbed - here, a failed poll."""
    if not have_homeassistant():
        skip("homeassistant not installed")
    diag = load("diagnostics")

    class Coord:
        last_exception = Exception(f"status fetch failed for {LOWER}")
        last_update_success = False
        update_interval = datetime.timedelta(seconds=300)
        data = {"_note": f"read for {LOWER}"}

    class Entry:
        entry_id = "e1"
        data = MappingProxyType({"vin": FAKE_VIN})
        options = MappingProxyType({})

    class Api:
        command_trail = [{"command": "RDL", "outcome": "error",
                          "message": f"reset for {LOWER}"}]

    class Hass:
        data = {"geely_connect_ex2": {"e1": {"coordinator": Coord(), "api": Api()}}}

    report = asyncio.run(diag.async_get_config_entry_diagnostics(Hass(), Entry()))
    text = json.dumps(report)
    assert "status fetch failed for" in text and "reset for" in text, text
    assert LOWER not in text.lower(), text


def test_an_action_names_a_vin_no_loaded_car_has_by_its_last_four_only():
    """Home Assistant logs a failed action's error, and the VIN was the
    owner's own or one typed close to it."""
    from test_platform_commands import _need_ha
    _need_ha()
    from homeassistant.exceptions import ServiceValidationError
    from test_init_lifecycle import _FakeApi, _mod, _service
    m = _mod()
    for given, named in (("L6T00000000000099", "...0099"), ("ABCD", "***")):
        _, run = _service(m, {"e1": {"vin": FAKE_VIN, "api": _FakeApi()}},
                          {"service_id": "RCT", "vin": given})
        try:
            run()
        except ServiceValidationError as e:
            assert str(e) == f"No configured Geely vehicle with VIN {named}", str(e)
        else:
            raise AssertionError(f"an unknown VIN {given!r} did not fail")


def _reached(m, bundles, data, name="fire_control", entity=None):
    """The keys of the bundles whose client a call reached, or the
    ServiceValidationError it raised."""
    import types
    from homeassistant.exceptions import ServiceValidationError
    from test_init_lifecycle import _Patched, _service
    _, run = _service(m, bundles, data, name=name)
    registry = types.SimpleNamespace(async_get=lambda h: types.SimpleNamespace(
        async_get=lambda eid: entity))
    try:
        with _Patched(m, er=registry):
            run()
    except ServiceValidationError as e:
        return e
    return [key for key, bundle in bundles.items() if bundle["api"].calls]


def test_an_action_takes_the_car_s_vin_in_another_case():
    """The app or a garage can write the car's VIN in another case than the
    entry holds (#126). On its own, a VIN written as an entry holds it picks
    that entry, and one held only in another case picks the entry that holds
    it so - unless two do, as entries made before v1.62.0 can for one car:
    taking the first would be a pick by load order. Beside an entity, it has
    to name that entity's car, in any case."""
    import types
    from test_platform_commands import _need_ha
    _need_ha()
    from test_init_lifecycle import _FakeApi, _mod
    m = _mod()
    mixed = "l6T" + FAKE_VIN[3:]
    assert len({FAKE_VIN, LOWER, mixed}) == 3

    def one(vin):
        return {"e1": {"vin": vin, "api": _FakeApi()}}

    def twins():
        return {"a": {"vin": FAKE_VIN, "api": _FakeApi()},
                "b": {"vin": LOWER, "api": _FakeApi()}}

    for bundles, given, expected in (
            (one(FAKE_VIN), LOWER, ["e1"]),
            (one(LOWER), FAKE_VIN, ["e1"]),
            ({"x": {"api": _FakeApi()}, **one(FAKE_VIN)}, LOWER, ["e1"]),
            (twins(), LOWER, ["b"]),
            (twins(), FAKE_VIN, ["a"])):
        got = _reached(m, bundles, {"service_id": "RCT", "vin": given})
        assert got == expected, (given, got)
    got = _reached(m, twins(), {"service_id": "RCT", "vin": mixed})
    assert "more than one" in str(got), got

    def on(key):
        return types.SimpleNamespace(platform="geely_connect_ex2", config_entry_id=key)

    trip = {"command": "stop", "entity_id": "sensor.car_b"}
    for bundles, given, expected in (
            ({"a": {"vin": "L6T00000000000011", "api": _FakeApi()},
              "b": {"vin": FAKE_VIN, "api": _FakeApi()}}, LOWER, ["b"]),
            ({"a": {"vin": "L6T00000000000011", "api": _FakeApi()},
              "b": {"vin": LOWER, "api": _FakeApi()}}, FAKE_VIN, ["b"])):
        got = _reached(m, bundles, {**trip, "vin": given},
                       name="set_scheduled_trip", entity=on("b"))
        assert got == expected, (given, got)
    got = _reached(m, {"b": {"api": _FakeApi()}, **one(FAKE_VIN)},
                   {**trip, "vin": LOWER}, name="set_scheduled_trip", entity=on("b"))
    assert getattr(got, "translation_key", None) == "conflicting_vehicle_target", got
