"""TUM SSO login (Shibboleth IdP at login.tum.de) with username + password.

Flow, as served by the IdP:
  Moodle /Shibboleth.sso/Login
    -> login.tum.de ...?execution=e1s1   local-storage check page   (_eventId_proceed)
    -> login.tum.de ...?execution=e1s2   j_username / j_password    (_eventId_proceed)
    -> auto-submit form with SAMLResponse -> Moodle /Shibboleth.sso/SAML2/POST
    -> Moodle /auth/shibboleth/index.php sets MoodleSession
Any other page (consent, MFA, password change, ...) aborts with a clear error.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote, urljoin

import httpx
from bs4 import BeautifulSoup

from .config import BASE_URL, MOODLE_HOST
from .errors import LoginFailed

IDP_ENTITY = "https://tumidp.lrz.de/idp/shibboleth"
SSO_START = (
    f"{BASE_URL}/Shibboleth.sso/Login?providerId={quote(IDP_ENTITY, safe='')}"
    f"&target={quote(BASE_URL + '/auth/shibboleth/index.php', safe='')}"
)
MAX_STEPS = 10
# The only host the password is ever sent to. Anything else aborts the login, so a
# changed MOODLE_BASE_URL or an unexpected redirect can never receive the password.
IDP_HOST = "login.tum.de"


@dataclass
class _Form:
    action: str
    fields: dict[str, str]  # values that a browser would submit by default
    names: set[str]  # every named control, including buttons/unchecked boxes


def _parse(r: httpx.Response) -> tuple[BeautifulSoup, list[_Form]]:
    soup = BeautifulSoup(r.text, "html.parser")
    forms = []
    for f in soup.find_all("form"):
        fields: dict[str, str] = {}
        names: set[str] = set()
        for el in f.find_all(["input", "button", "textarea", "select"]):
            name = el.get("name")
            if not name:
                continue
            names.add(name)
            kind = (el.get("type") or "").lower()
            if el.name == "button" or kind in ("submit", "button", "checkbox", "radio"):
                continue
            if el.has_attr("disabled"):
                continue
            fields[name] = el.get("value", "")
        forms.append(_Form(urljoin(str(r.url), f.get("action") or str(r.url)), fields, names))
    return soup, forms


def _page_message(soup: BeautifulSoup) -> str:
    for sel in (".form-error", ".output--error", ".alert-danger", ".error", "[role=alert]"):
        if (el := soup.select_one(sel)) and (text := el.get_text(" ", strip=True)):
            return text
    return soup.title.get_text(strip=True) if soup.title else ""


def _require_host(url: str, host: str) -> None:
    u = httpx.URL(url)
    if u.scheme != "https" or u.host != host:
        raise LoginFailed(f"Refusing to send login data to {u.scheme}://{u.host} (expected https://{host}).")


async def sso_login(http: httpx.AsyncClient, username: str, password: str) -> None:
    """Run the SSO flow on `http`; on success its cookie jar holds a MoodleSession."""
    r = await http.get(SSO_START)
    sent_credentials = False
    for _ in range(MAX_STEPS):
        soup, forms = _parse(r)

        # Final hop: IdP hands the SAML assertion back to Moodle.
        if saml := next((f for f in forms if "SAMLResponse" in f.fields), None):
            _require_host(saml.action, MOODLE_HOST)
            r = await http.post(saml.action, data=saml.fields)
            continue

        if r.url.host == MOODLE_HOST:
            if r.url.path.startswith("/login/"):
                raise LoginFailed("Moodle did not accept the SSO login.")
            return  # logged in

        if login := next((f for f in forms if "j_password" in f.names), None):
            if sent_credentials:
                msg = _page_message(soup) or "username or password rejected"
                raise LoginFailed(f"TUM login failed: {msg}")
            _require_host(login.action, IDP_HOST)
            sent_credentials = True
            data = {**login.fields, "j_username": username, "j_password": password,
                    "_eventId_proceed": ""}
            r = await http.post(login.action, data=data)
            continue

        if ls := next((f for f in forms if "shib_idp_ls_supported" in f.names), None):
            r = await http.post(ls.action, data={**ls.fields, "_eventId_proceed": ""})
            continue

        raise LoginFailed(
            f"Unexpected step in TUM login at {r.url.host}{r.url.path} "
            f"('{_page_message(soup)}'). Log in once in a browser to complete it "
            "(e.g. consent, MFA or password change), then retry."
        )
    raise LoginFailed("TUM login did not finish (too many redirects/steps).")
