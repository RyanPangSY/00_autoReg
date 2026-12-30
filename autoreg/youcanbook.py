"""YouCanBook.me availability client.

Used only to read calendar availability and page titles. Booking itself
stays on the original Selenium page flow.
"""
import random
import string

import requests

API_BASE = "https://api.youcanbook.me"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
)


def _rand7():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(random.choice(alphabet) for _ in range(7))


class YCBMError(Exception):
    def __init__(self, code, message, http_status=None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.http_status = http_status


class YouCanBookClient:
    """A single intent session bound to one YouCanBook.me subdomain."""

    def __init__(self, subdomain, session=None):
        self.subdomain = subdomain
        self.v2 = False
        self.intent_id = None
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "content-type": "application/json",
                "User-Agent": USER_AGENT,
                "X-Browser-Id": _rand7(),
                "X-Session-Id": _rand7(),
            }
        )

    @property
    def _v(self):
        return 2 if self.v2 else 1

    def _request(self, method, path, payload=None):
        headers = {"X-Request-Id": "BA-" + _rand7()}
        try:
            resp = self.session.request(
                method,
                API_BASE + path,
                json=payload,
                headers=headers,
                timeout=30,
            )
        except requests.exceptions.RequestException as e:
            raise YCBMError("REQUEST_ERROR", str(e)) from e
        if resp.status_code >= 400:
            raise self._error_from(resp)
        if not resp.content:
            return {}
        return resp.json()

    @staticmethod
    def _error_from(resp):
        code = f"http_{resp.status_code}"
        message = resp.text[:500]
        try:
            body = resp.json()
            code = body.get("code") or code
            message = body.get("message") or message
        except ValueError:
            pass
        return YCBMError(code, message, resp.status_code)

    def create_intent(self):
        """Create a fresh booking intent; follows V2_REQUIRED to /v2/intents."""
        path = "/v2/intents" if self.v2 else "/v1/intents"
        body = {"slug": self.subdomain} if self.v2 else {"subdomain": self.subdomain}
        try:
            data = self._request("POST", path, body)
        except YCBMError as e:
            if not self.v2 and e.code == "V2_REQUIRED":
                self.v2 = True
                return self.create_intent()
            raise
        if isinstance(data, dict) and data.get("data") and isinstance(data["data"], dict):
            data = data["data"]
        self.intent_id = data.get("id")
        if not self.intent_id:
            raise YCBMError("NO_INTENT_ID", f"intent creation returned no id: {data}")
        return data

    def get_context(self):
        return self._request("GET", f"/v{self._v}/intents/{self.intent_id}/context")

    def availability_key(self, date_iso):
        """date_iso: 'YYYY-MM-DD'."""
        param = "startSearchAt" if not self.v2 else "startSearchOn"
        path = (
            f"/v{self._v}/intents/{self.intent_id}/availability"
            f"{'_key' if self.v2 else 'key'}?{param}={date_iso}"
        )
        data = self._request("GET", path)
        return data.get("key")

    def availabilities(self, key):
        suffix = "?includeBusySlots=false" if self.v2 else ""
        return self._request("GET", f"/v{self._v}/availabilities/{key}{suffix}")
