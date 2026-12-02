import json
import logging
import ssl
from http.client import HTTPException
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import urlopen

import certifi


_CACHE_TTL_SECONDS = 15 * 60
_FAILURE_RETRY_SECONDS = 60
_REQUEST_TIMEOUT_SECONDS = 5


class CloudCoverageGateway:
    """Read Open-Meteo's current cloud cover for a single location."""

    def __init__(self, latitude: float, longitude: float):
        query = urlencode({"latitude": latitude, "longitude": longitude, "current": "cloud_cover"})
        self._url = f"https://api.open-meteo.com/v1/forecast?{query}"
        self._ssl_context = ssl.create_default_context(cafile=certifi.where())
        self._coverage: float | None = None
        self._refresh_at = 0.0
        self._lock = Lock()

    def get_cloud_coverage(self) -> float | None:
        """Return total cloud cover in percent, or None if unavailable."""
        with self._lock:
            if monotonic() >= self._refresh_at:
                try:
                    self._coverage = self._fetch()
                    delay = _CACHE_TTL_SECONDS
                except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
                    logging.getLogger(__name__).warning("Cloud coverage unavailable: %s", error)
                    self._coverage = None
                    delay = _FAILURE_RETRY_SECONDS
                self._refresh_at = monotonic() + delay
            return self._coverage

    def _fetch(self) -> float:
        with urlopen(self._url, timeout=_REQUEST_TIMEOUT_SECONDS, context=self._ssl_context) as response:
            coverage = json.load(response)["current"]["cloud_cover"]
        if type(coverage) not in (int, float) or not 0 <= coverage <= 100:
            raise ValueError("Invalid cloud_cover percentage")
        return float(coverage)
