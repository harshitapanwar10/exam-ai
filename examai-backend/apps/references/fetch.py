"""Download a PUBLIC document link safely (no internal network addresses, size and time limits)."""
import ipaddress
import socket
from urllib.parse import urlparse

import requests
from django.conf import settings

USER_AGENT = "EXAMAI/1.0 (reference library; https://github.com/harshitapanwar10/exam-ai)"


class FetchError(Exception):
    pass


def _check_host(host: str):
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise FetchError("That web address could not be found.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise FetchError("That address points to a private network, so it was not opened.")


LOGIN_WALLED = ("scribd.com", "slideshare.net", "everand.com")     # need an account/subscription: never scraped or bypassed


def fetch_public(url: str, max_bytes: int | None = None):
    """-> (bytes, content_type). Redirects are followed manually so every hop is checked."""
    max_bytes = max_bytes or settings.REFERENCE_MAX_BYTES
    for _ in range(4):
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise FetchError("Only http:// or https:// links can be used.")
        if any(p.hostname.lower() == d or p.hostname.lower().endswith("." + d) for d in LOGIN_WALLED):
            raise FetchError("This site (Scribd and similar) only shows its books to signed-in or subscribed readers, so EXAMAI cannot and will not "
                             "download it automatically. Download the PDF yourself if you are allowed to, then press 'Upload PDF' on this book.")
        _check_host(p.hostname)
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30, stream=True, allow_redirects=False)
        except requests.RequestException as e:
            raise FetchError(f"The link could not be opened ({e.__class__.__name__}).")
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            url = requests.compat.urljoin(url, r.headers["Location"]); r.close(); continue
        if r.status_code >= 400:
            raise FetchError(f"The website answered with error {r.status_code}.")
        data = bytearray()
        for part in r.iter_content(65536):
            data += part
            if len(data) > max_bytes:
                raise FetchError(f"The file is bigger than {max_bytes // (1024 * 1024)} MB.")
        return bytes(data), (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    raise FetchError("Too many redirects.")
