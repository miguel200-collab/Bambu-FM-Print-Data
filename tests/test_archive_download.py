import pytest

from station.archive_download import (
    download_signing_key,
    resolve_archive_path,
    sign_download_token,
    verify_download_token,
)

JOB = "123e4567-e89b-42d3-a456-426614174000"
NOW = 1_800_000


def test_resolve_archive_rejects_traversal(tmp_path):
    inbox = tmp_path / "inbox"
    (inbox / "ab123").mkdir(parents=True)
    good = inbox / "ab123" / "ab123_part.gcode.3mf"
    good.write_bytes(b"x")
    assert resolve_archive_path(inbox, "ab123", "ab123/ab123_part.gcode.3mf") == good
    with pytest.raises(ValueError):
        resolve_archive_path(inbox, "ab123", "../secret.gcode.3mf")
    with pytest.raises(ValueError):
        resolve_archive_path(inbox, "ab123", "cd456/ab123_part.gcode.3mf")


def test_download_token_round_trip_and_expiry():
    key = download_signing_key("webhook-secret-value")
    token = sign_download_token(signing_key=key, job_id=JOB, netid="ab123", exp=NOW + 60)
    claims, err = verify_download_token(token, key, NOW)
    assert err is None and claims["job_id"] == JOB and claims["netid"] == "ab123"
    _, err2 = verify_download_token(token, key, NOW + 61)
    assert err2 == "expired"
    _, err3 = verify_download_token(token + "x", key, NOW)
    assert err3 == "bad-signature"