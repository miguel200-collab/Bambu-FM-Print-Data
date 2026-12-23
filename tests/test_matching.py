from station.matching import (
    EXACT,
    NONE,
    NORMALIZED,
    is_calibration_job,
    match_confidence,
    normalize_name,
    strip_ext,
)


def test_strip_ext_handles_every_known_extension():
    assert strip_ext("a.gcode.3mf") == "a"
    assert strip_ext("a.3mf.gcode") == "a"
    assert strip_ext("a.3mf") == "a"
    assert strip_ext("a.gcode") == "a"
    assert strip_ext("A.GCODE.3MF") == "A"
    assert strip_ext("plain") == "plain"
    assert strip_ext(None) == ""


def test_strip_ext_prefers_longest_extension():
    # ".gcode.3mf" must be removed whole, not just ".3mf".
    assert strip_ext("benchy.gcode.3mf") == "benchy"


def test_normalize_name_ignores_case_and_punctuation():
    assert normalize_name("ab123_My Part-v2.gcode.3mf") == "ab123mypartv2"
    assert normalize_name(None) == ""


def test_calibration_jobs_detected():
    assert is_calibration_job("auto_hms_check_for_user.gcode")
    assert is_calibration_job("AUTO_HMS_x")
    assert not is_calibration_job("benchy")
    assert not is_calibration_job(None)


def test_match_exact():
    assert match_confidence("ab123_benchy", "ab123_benchy.gcode.3mf") == EXACT


def test_match_normalized():
    assert match_confidence("ab123 Benchy", "ab123_benchy.gcode.3mf") == NORMALIZED


def test_match_none():
    assert match_confidence("something_else", "ab123_benchy.gcode.3mf") == NONE
    assert match_confidence(None, "x.gcode.3mf") == NONE
    assert match_confidence("x", None) == NONE


def test_calibration_never_matches():
    assert match_confidence("auto_hms_check_for_user.gcode", "auto_hms_check_for_user.gcode.3mf") == NONE


# --------------------------------------------------------------------------- netid parity

def test_normalize_netid_matches_the_shared_fixture():
    """The same cases are asserted against the TypeScript twin in web/lib/labeling.test.ts."""
    import json
    from pathlib import Path

    from station.matching import normalize_netid

    cases = json.loads((Path(__file__).parent / "fixtures" / "netid_cases.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) >= 10
    for raw, expected in cases:
        assert normalize_netid(raw) == (expected or ""), raw
    assert normalize_netid(None) == ""


def test_public_job_display_name_strips_netid_prefix():
    from station.matching import public_job_display_name

    assert public_job_display_name("ab1234_benchy.gcode.3mf") == "benchy"
    assert public_job_display_name("bracket.gcode.3mf") == "bracket"
    assert public_job_display_name(None) is None


def test_printer_slug_is_non_identifying():
    from station.matching import printer_slug

    assert printer_slug("The Allee") == "the_allee"
    assert "S00" not in printer_slug("Printer 1 — Bambu X1C")


def test_sanitize_name():
    from station.matching import sanitize_name
    assert sanitize_name("Miguel Ramirez") == "Miguel_Ramirez"
    assert sanitize_name("ab123") == "ab123"
    assert sanitize_name("a/b\\c") == "a_b_c"
    assert sanitize_name("") == "anon"
    assert sanitize_name(None) == "anon"
