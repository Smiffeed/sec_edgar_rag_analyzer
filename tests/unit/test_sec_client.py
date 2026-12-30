"""SEC requests: contact, rate limit, retries, and the URLs that are allowed. No network, no real waiting."""

import http.client

import pytest

from src.ingestion import sec
from src.ingestion.sec import (
    ContactMissing,
    SecClient,
    SecError,
    SecForbidden,
    SecNotFound,
    cik_number,
    document_url,
    http_fetch,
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
    with pytest.raises(SecNotFound, match="404"):  # its own subclass of SecError: callers never compare message text
        fake.client.get(submissions_url(1))
    assert issubclass(SecNotFound, SecError) and not issubclass(SecNotFound, SecForbidden)
    fake = FakeSec({URL: 410})
    with pytest.raises(SecError, match="410") as raised:
        fake.client.get(URL)
    assert type(raised.value) is SecError
    assert len(fake.calls) == 1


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


@pytest.mark.parametrize("encoding", ["gzip", "GZIP", "br", "deflate", "identity, gzip"])
def test_a_compressed_body_is_refused_whatever_the_case_of_the_header_name(encoding):
    for name in ("Content-Encoding", "content-ENCODING"):
        fake = FakeSec({URL: (200, {name: encoding})})
        with pytest.raises(SecError, match="Content-Encoding"):
            fake.client.get(URL)
        assert len(fake.calls) == 1 and fake.calls[0][1]["Accept-Encoding"] == "identity"


def test_an_identity_encoding_is_fine():
    assert FakeSec({URL: (200, {"Content-Encoding": " Identity "})}).client.get(URL) == b""


class FakeConnection:
    """Stands in for http.client.HTTPSConnection: `script` is a list of (status, headers, body-or-exception)."""

    script, opened, requests = [], [], []

    def __init__(self, host, timeout):
        self.host, self.timeout, self.closed = host, timeout, False
        FakeConnection.opened.append(self)

    def request(self, method, path, headers):
        FakeConnection.requests.append((self.host, method, path, headers))

    def getresponse(self):
        status, headers, body = FakeConnection.script.pop(0)
        if isinstance(status, Exception):
            raise status

        class Response:
            def __init__(self):
                self.status = status

            def getheaders(self):
                return list(headers.items())

            def read(self):
                if isinstance(body, Exception):
                    raise body
                return body

        return Response()

    def close(self):
        self.closed = True


@pytest.fixture
def connection(monkeypatch):
    FakeConnection.script, FakeConnection.opened, FakeConnection.requests = [], [], []
    monkeypatch.setattr(sec.http.client, "HTTPSConnection", FakeConnection)
    return FakeConnection


def client():
    fake = FakeSec()
    return SecClient("Test Company test@invalid.example", http_fetch, lambda: fake.now, fake.sleep), fake


def test_a_cut_off_body_and_a_timeout_while_reading_are_retried_and_each_connection_is_closed(connection):
    connection.script = [
        (200, {}, http.client.IncompleteRead(b"par", 10)),
        (200, {}, TimeoutError("timed out")),
        (200, {}, http.client.BadStatusLine("")),
        (200, {"Content-Type": "text/html"}, b"whole"),
    ]
    sec_client, fake = client()
    assert sec_client.get(URL) == b"whole"
    assert fake.sleeps == [2, 4, 8] and len(connection.opened) == 4 and all(c.closed for c in connection.opened)
    assert connection.requests[0][:3] == ("data.sec.gov", "GET", "/submissions/CIK0000320193.json")
    assert connection.requests[0][3]["User-Agent"] == CONTACT and connection.opened[0].timeout == sec.TIMEOUT


def test_a_redirect_is_not_followed_and_is_reported(connection):
    connection.script = [(301, {"Location": "https://evil.example/x"}, b"")]
    sec_client, _ = client()
    with pytest.raises(SecError, match="HTTP 301"):
        sec_client.get(URL)
    assert [r[0] for r in connection.requests] == ["data.sec.gov"]  # no second request, to any host
