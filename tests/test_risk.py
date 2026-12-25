"""Risk rules (FR-5, FR-6) and the safety limit."""
import re

import pytest

from aquaguard import i18n
from aquaguard.risk import FIELD_TESTS, NEXT_STEPS, score_leak, screen_water


@pytest.mark.parametrize("ph, level", [
    (6.5, "unflagged"), (8.5, "unflagged"), (7.0, "unflagged"),
    (6.4, "medium"), (8.6, "medium"), (5.5, "medium"), (9.5, "medium"),
    (5.4, "high"), (9.6, "high"), (0, "high"), (14, "high"),
])
def test_ph_boundaries(ph, level):
    assert screen_water(ph=ph)[0] == level


@pytest.mark.parametrize("tds, level", [
    (1000, "unflagged"), (1001, "medium"), (1999, "medium"), (2000, "high"), (0, "unflagged"),
])
def test_tds_boundaries(tds, level):
    assert screen_water(tds=tds)[0] == level


@pytest.mark.parametrize("turbidity, level", [
    (5, "unflagged"), (5.1, "medium"), (9.9, "medium"), (10, "high"),
])
def test_turbidity_boundaries(turbidity, level):
    assert screen_water(turbidity=turbidity)[0] == level


@pytest.mark.parametrize("test", [t for t in FIELD_TESTS if t != "none"])
def test_positive_field_test_is_always_high(test):
    level, reasons = screen_water(ph=7.2, tds=300, turbidity=1, field_test=test)
    assert level == "high"
    assert reasons[0][0] == f"r.field_{test}"
    assert screen_water(field_test=test)[0] == "high"


def test_no_input_is_not_enough_data():
    assert screen_water() == ("unknown", [["r.none", {}]])


def test_worst_reading_wins_and_every_flag_has_a_reason():
    level, reasons = screen_water(ph=6.0, tds=2500, turbidity=6)
    assert level == "high"
    assert [k for k, _ in reasons] == ["r.ph_out", "r.tds_far", "r.turb_out"]


def test_inside_limits_still_recommends_lab_test():
    level, reasons = screen_water(ph=7.2, tds=500, turbidity=1)
    assert level == "unflagged"
    assert reasons == [["r.inside", {}]]
    assert NEXT_STEPS["unflagged"] == ["s.unflagged_1"]


def test_leak_score_matches_documented_formula():
    for spread in (1, 2, 3):
        for blocked in (0, 1):
            for nearby in range(0, 6):
                total = spread + 2 * blocked + min(nearby, 3)
                want = "high" if total >= 5 else "medium" if total >= 3 else "low"
                level, reasons, score = score_leak(spread, blocked, nearby)
                assert (level, score) == (want, total)
                assert reasons[-1] == ["r.total", {"total": total}]


def test_bad_inputs_are_refused():
    with pytest.raises(ValueError):
        score_leak(4, 0, 0)
    with pytest.raises(ValueError):
        screen_water(field_test="lead")


def test_no_text_ever_calls_water_safe():
    """Safety limit: no interface text, in any language, uses the word 'safe'."""
    for key, entry in i18n.T.items():
        for lang, text in entry.items():
            if not text:
                continue
            assert not re.search(r"\bsafe\b", text, re.I), (key, lang)
            assert "محفوظ" not in text, (key, lang)


def test_every_reason_and_step_key_is_translated():
    keys = {k for _, steps in NEXT_STEPS.items() for k in steps}
    keys |= {"r.none", "r.inside", "r.ph_out", "r.ph_far", "r.tds_out", "r.tds_far",
             "r.turb_out", "r.turb_far", "r.blocked", "r.nearby", "r.total",
             "r.spread_1", "r.spread_2", "r.spread_3"}
    keys |= {f"r.field_{t}" for t in FIELD_TESTS if t != "none"}
    for key in keys:
        for lang in i18n.LANGS:
            assert i18n.T[key][lang], (key, lang)
