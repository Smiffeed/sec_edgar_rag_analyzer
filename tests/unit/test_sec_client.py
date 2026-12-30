"""SEC requests: contact, rate limit, retries, and the URLs that are allowed. No network, no real waiting."""

import pytest

from src.ingestion.sec import (
    ContactMissing,
    SecError,
    SecForbidden,
    cik_number,
    document_url,
    submissions_url,
    user_agent,
)
from tests.fakes import FakeSec

URL = submissions_url(320193)
CONTACT = "Test Company test@invalid.example"


@pytest.mark.parametrize("env", [
    {},
    {"COMPANY": "Acme", "EMAIL": ""},
    {"COMPANY": "  ", "EMAIL": "a@b.org"},
    {"COMPANY": "yourprojectnameorany", "EMAIL": "a@b.org"},  # the placeholders of .env.example
    {"COMPANY": "Acme", "EMAIL": "YourEmail@example.com"},
])
def test_missing_or_placeholder_contact_fails_with_a_clear_message(env):
    with pytest.raises(ContactMissing, match="COMPANY and EMAIL"):
        user_agent(env)


def test_contact_is_sent_in_the_user_agent_and_never_in_errors():
    fake = FakeSec({URL: [500], submissions_url(1): 404})
    with pytest.raises(SecError) as server_error:
        fake.client.get(URL)
    with pytest.raises(SecError) as client_error:
        fake.client.get(submissions_url(1))
    assert {headers["User-Agent"] for _, headers, _ in fake.calls} == {CONTACT}
    for error in (server_error, client_error):
        assert "test@invalid.example" not in str(error.value) and "Test Company" not in str(error.value)


def test_never_more_than_eight_requests_in_any_second_retries_included():
    fake = FakeSec({URL: [429, 500, 200]})
    for _ in range(12):
        fake.client.get(URL)
        fake.routes[URL] = [200]
    starts = [t for _, _, t in fake.calls]
    assert len(starts) == 14
    assert all(later - earlier >= 1.0 for earlier, later in zip(starts, starts[8:], strict=False))


def test_429_waits_as_long_as_retry_after_asks_but_not_longer_than_the_cap():
    fake = FakeSec({URL: [(429, {"Retry-After": "7"}), (429, {"retry-after": "3600"}), b"ok"]})
    assert fake.client.get(URL) == b"ok"
    assert [s for s in fake.sleeps if s >= 1] == [7, 60]


def test_5xx_and_timeouts_are_retried_with_longer_waits_then_reported():
    fake = FakeSec({URL: [500, TimeoutError(), 503, b"ok"]})
    assert fake.client.get(URL) == b"ok"
    assert fake.sleeps == [2, 4, 8]
    always = FakeSec({URL: [TimeoutError()]})
    with pytest.raises(SecError, match="TimeoutError"):
        always.client.get(URL)
    assert len(always.calls) == 6 and always.sleeps[:5] == [2, 4, 8, 16, 32]


def test_403_stops_at_once_and_other_client_errors_are_not_retried():
    fake = FakeSec({URL: 403, submissions_url(1): 404})
    with pytest.raises(SecForbidden, match="403"):
        fake.client.get(URL)
    with pytest.raises(SecError, match="404"):
        fake.client.get(submissions_url(1))
    assert len(fake.calls) == 2


@pytest.mark.parametrize("url", [
    "http://data.sec.gov/submissions/CIK0000320193.json",
    "https://evil.example/submissions/CIK0000320193.json",
    "https://www.sec.gov@evil.example/x",
    "file:///etc/passwd",
])
def test_urls_outside_sec_are_refused_before_any_request(url):
    fake = FakeSec()
    with pytest.raises(SecError, match="outside SEC"):
        fake.client.get(url)
    assert not fake.calls


def test_urls_are_built_only_from_values_of_the_expected_shape():
    assert submissions_url(320193) == "https://data.sec.gov/submissions/CIK0000320193.json"
    assert submissions_url(320193, "CIK0000320193-submissions-001.json").endswith("-submissions-001.json")
    assert document_url(320193, "0000320193-23-000106", "aapl-20230930.htm") == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/aapl-20230930.htm"
    )
    assert document_url(320193, "0000320193-23-000106", "").endswith("/320193/0000320193-23-000106.txt")
    for bad in ("../../x.htm", "a/b.htm", "a b.htm", "..", ".hidden", "a.htm?x=1", "a.htm#f"):
        with pytest.raises(SecError, match="file name"):
            document_url(320193, "0000320193-23-000106", bad)
    for bad in ("0000320193-23-00010", "../0000320193-23-000106", "0000320193-23-000106/x"):
        with pytest.raises(SecError, match="accession number"):
            document_url(320193, bad, "a.htm")
    with pytest.raises(SecError, match="file name"):
        submissions_url(320193, "../CIK0000320193.json")
    for bad in ("abc", "1;rm", "-5", "12345678901", "", "3.2"):
        with pytest.raises(ValueError, match="CIK"):
            cik_number(bad)
