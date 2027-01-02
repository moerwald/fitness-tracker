"""Asking the app under test, for the test tools in this folder."""

import http.client
import http.cookiejar
import json
import time
import urllib.error
import urllib.request


def browser() -> urllib.request.OpenerDirector:
    """Keeps the session cookie. No proxy: the app is on this computer."""
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )


def send(
    opener: urllib.request.OpenerDirector,
    url: str,
    body: object = None,
    headers: dict[str, str] | None = None,
    *,
    timeout: float,
) -> http.client.HTTPResponse:
    """GET, or POST with `body` as JSON. Any error status raises."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", **(headers or {})}
    request = urllib.request.Request(url, data=data, headers=headers)
    response: http.client.HTTPResponse = opener.open(request, timeout=timeout)
    return response


def wait_for(
    url: str,
    opener: urllib.request.OpenerDirector | None = None,
    *,
    error_counts: bool,
) -> bool:
    """Whether something answers at this address within 30 seconds.
    `error_counts`: an answer with an error status is an answer too."""
    ask = opener.open if opener else urllib.request.urlopen
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with ask(url, timeout=2):
                return True
        except urllib.error.HTTPError:
            if error_counts:
                return True
        except OSError:
            pass
        time.sleep(0.2)
    return False
