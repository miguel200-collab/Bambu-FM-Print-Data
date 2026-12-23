import pytest

from station.blob_urls import is_allowed_blob_url, validate_blob_https_url


def test_allows_vercel_blob_hosts():
    assert is_allowed_blob_url("https://abcdef.public.blob.vercel-storage.com/incoming/a")
    assert is_allowed_blob_url("https://abcdef.blob.vercel-storage.com/x")


@pytest.mark.parametrize(
    "url",
    [
        "http://x.blob.vercel-storage.com/a",
        "https://evil.com/incoming/a",
        "https://user:pass@x.blob.vercel-storage.com/a",
        "https://x.blob.vercel-storage.com:8443/a",
        "ftp://x.blob.vercel-storage.com/a",
    ],
)
def test_rejects_unsafe_urls(url: str):
    assert not is_allowed_blob_url(url)
    with pytest.raises(ValueError):
        validate_blob_https_url(url)