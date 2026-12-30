"""SEC HTTP: one throttle for every request, retries with longer waits, and only URLs built here.

The fetch, the clock and the sleep are arguments, so tests need no network and never really wait.
The contact (company and email) is only ever sent in the User-Agent: it is never logged or put in an error.
"""

import http.client
import re
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

HOSTS = {"data.sec.gov", "www.sec.gov"}
MAX_REQUESTS_PER_SECOND = 8
RETRY_WAITS = (2, 4, 8, 16, 32)  # seconds before each retry of a 429, 5xx or timeout
MAX_RETRY_AFTER = 60  # seconds: the longest wait that a Retry-After header can ask for
TIMEOUT = 30
PLACEHOLDERS = {"youremail@example.com", "yourprojectnameorany"}  # the values in .env.example

# fetch(url, headers, timeout) -> (status, headers, body); a timeout or connection failure raises OSError
Fetch = Callable[[str, Mapping[str, str], float], tuple[int, Mapping[str, str], bytes]]


class SecError(Exception):
    """One request failed for good; the caller can go on with the next Filing."""


class SecNotFound(SecError):
    """SEC answered 404: the address does not exist."""


class SecForbidden(Exception):
    """SEC answered 403: stop the whole step."""


class ContactMissing(Exception):
    pass


def user_agent(env: Mapping[str, str]) -> str:
    company, email = (env.get(name, "").strip() for name in ("COMPANY", "EMAIL"))
    if not company or not email or company.lower() in PLACEHOLDERS or email.lower() in PLACEHOLDERS:
        raise ContactMissing("Set COMPANY and EMAIL to your own values: SEC requires a contact in the User-Agent.")
    return f"{company} {email}"


def http_fetch(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    parts = urlsplit(url)
    connection = http.client.HTTPSConnection(parts.hostname, timeout=timeout)  # redirects are not followed
    try:
        connection.request("GET", parts.path, headers=dict(headers))
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    except http.client.HTTPException as error:
        raise OSError(type(error).__name__) from error
    finally:
        connection.close()


def _match(pattern: str, value: str, what: str) -> str:
    if not re.fullmatch(pattern, value):
        raise SecError(f"Unexpected {what} from SEC: {value!r}")
    return value


def cik_number(value: str | int) -> int:
    """A CIK is only digits; anything else must never reach a URL."""
    text = str(value)
    if not re.fullmatch(r"[0-9]{1,10}", text):
        raise ValueError(f"CIK must be a number of up to 10 digits: {text!r}")
    return int(text)


def submissions_url(cik: int, name: str | None = None) -> str:
    """The company's `submissions` JSON, or one of its extra files (for example CIK0000320193-submissions-001.json)."""
    name = _match(r"CIK[0-9]{10}-submissions-[0-9]{3}\.json", name, "file name") if name else f"CIK{cik_number(cik):010d}.json"
    return f"https://data.sec.gov/submissions/{name}"


def document_url(cik: int, accession_number: str, primary_document: str) -> str:
    """The main document of a Filing; with no primary document, the full submission file."""
    accession_number = _match(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession_number, "accession number")
    base = f"https://www.sec.gov/Archives/edgar/data/{cik_number(cik)}"
    if not primary_document:
        return f"{base}/{accession_number}.txt"
    name = _match(r"[A-Za-z0-9][A-Za-z0-9._-]*", primary_document, "file name")
    return f"{base}/{accession_number.replace('-', '')}/{name}"


class SecClient:
    def __init__(
        self, user_agent: str, fetch: Fetch = http_fetch,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
    ):
        self.user_agent, self.fetch, self.clock, self.sleep = user_agent, fetch, clock, sleep
        self._next_start = 0.0

    def _throttle(self) -> None:
        """One start every 1/8 s for the whole process, retries included."""
        now = self.clock()
        if now < self._next_start:
            self.sleep(self._next_start - now)
            now = self._next_start
        self._next_start = now + 1 / MAX_REQUESTS_PER_SECOND

    def get(self, url: str) -> bytes:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in HOSTS:
            raise SecError(f"Refusing a URL outside SEC: {url}")
        for attempt in range(len(RETRY_WAITS) + 1):
            self._throttle()
            try:
                status, headers, body = self.fetch(url, {"User-Agent": self.user_agent, "Accept-Encoding": "identity"}, TIMEOUT)
                headers = {k.lower(): v for k, v in headers.items()}
                reason = f"HTTP {status}"
            except OSError as error:
                status, headers, body, reason = None, {}, b"", type(error).__name__
            if status == 200:
                if headers.get("content-encoding", "identity").strip().lower() != "identity":
                    raise SecError(f"Content-Encoding {headers['content-encoding']!r} for {url}: only uncompressed bodies are stored")
                return body
            if status == 403:
                raise SecForbidden(f"SEC answered 403 for {url}: the contact in COMPANY and EMAIL is probably missing or refused")
            if status == 404:
                raise SecNotFound(f"{reason} for {url}")
            if status is not None and status != 429 and status < 500:
                raise SecError(f"{reason} for {url}")
            if attempt == len(RETRY_WAITS):
                raise SecError(f"{reason} for {url} after {attempt + 1} tries")
            wait = RETRY_WAITS[attempt]
            if headers.get("retry-after", "").isdigit():
                wait = min(int(headers["retry-after"]), MAX_RETRY_AFTER)
            self.sleep(wait)
        raise AssertionError("unreachable")
