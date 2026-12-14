"""Browserextensies: ondertekende Firefox-XPI opladen (beheerder) en openbaar uitleveren."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

from app import plugins
from app.core.config import get_settings
from app.services.browser_extensions import FIREFOX_ID

URL = "/api/v1/browser-extensions"


def xpi(
    gecko_id: str = FIREFOX_ID,
    version: str = "0.5.0",
    signed: bool = True,
    update_url: str | None = None,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        gecko = {"id": gecko_id, **({"update_url": update_url} if update_url else {})}
        manifest = {
            "manifest_version": 3,
            "version": version,
            "browser_specific_settings": {"gecko": gecko},
        }
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr("background.js", "// code")
        if signed:
            z.writestr("META-INF/cose.sig", b"\x00sig")
            z.writestr("META-INF/mozilla.rsa", b"\x00rsa")
    return buf.getvalue()


def body(data: bytes) -> dict:
    return {"data_b64": base64.b64encode(data).decode()}


def test_firefox_id_matches_extension_manifest():
    manifest = json.loads((Path(__file__).parents[2] / "extension" / "manifest.json").read_text())
    assert manifest["browser_specific_settings"]["gecko"]["id"] == FIREFOX_ID


async def test_upload_signed_xpi_and_public_download(admin, make_client):
    r = await admin.get(URL)
    public = get_settings().public_url.rstrip("/")
    assert r.status_code == 200 and r.json() == {
        "firefox_id": FIREFOX_ID,
        "firefox_signed": None,
        "updates_url": f"{public}{URL}/updates.json",
    }
    anon = await make_client()
    assert (await anon.get(f"{URL}/firefox.xpi")).status_code == 404

    h = admin.mutating_headers()
    for bad, why in (
        (xpi(signed=False), "niet ondertekend"),
        (xpi(gecko_id="iets@anders"), "niet VaultX Invuller"),
        (xpi(version="1.0"), "versie"),
        (b"geen zip", "Geen geldig XPI"),
    ):
        r = await admin.put(f"{URL}/firefox", json=body(bad), headers=h)
        assert r.status_code == 422 and why in r.text, (why, r.text)

    data = xpi()
    r = await admin.put(f"{URL}/firefox", json=body(data), headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == "0.5.0" and r.json()["size"] == len(data)
    # Zonder update_url in de manifest werkt Firefox deze versie niet zelf bij.
    assert r.json()["update_url"] is None

    # Openbaar, zonder aanmelding, als XPI (Firefox start dan de installatie).
    r = await anon.get(f"{URL}/firefox.xpi")
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-type"] == "application/x-xpinstall"

    # Een nieuwere versie vervangt de oude.
    r = await admin.put(f"{URL}/firefox", json=body(xpi(version="0.5.1")), headers=h)
    assert r.json()["version"] == "0.5.1"
    assert (await admin.get(URL)).json()["firefox_signed"]["version"] == "0.5.1"

    # Iemand zonder beheerrechten ziet het, maar kan niets opladen of weghalen.
    bob = await make_client()
    await bob.login("bob")
    assert (await bob.get(URL)).json()["firefox_signed"]["version"] == "0.5.1"
    assert (
        await bob.put(f"{URL}/firefox", json=body(data), headers=bob.mutating_headers())
    ).status_code == 403
    assert (await bob.delete(f"{URL}/firefox", headers=bob.mutating_headers())).status_code == 403

    assert (await admin.delete(f"{URL}/firefox", headers=h)).status_code == 204
    assert (await anon.get(f"{URL}/firefox.xpi")).status_code == 404
    assert (await admin.delete(f"{URL}/firefox", headers=h)).status_code == 404


async def test_plugin_invuller_off_hides_downloads(admin):
    settings = get_settings()
    old = settings.plugins_disabled
    try:
        settings.plugins_disabled = ["invuller"]
        assert not plugins.is_enabled("invuller", settings)
        assert (await admin.get(URL)).status_code == 404
    finally:
        settings.plugins_disabled = old


async def test_firefox_updates_json_follows_the_signed_xpi(admin, make_client):
    """Client-apps 14/12, punt 1: updates.json voor een ondertekende XPI met update_url."""
    anon = await make_client()
    public = get_settings().public_url.rstrip("/")
    r = await anon.get(f"{URL}/updates.json")
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-cache")
    assert r.headers["content-type"].startswith("application/json")
    assert r.json() == {"addons": {FIREFOX_ID: {"updates": []}}}

    url = f"{public}{URL}/updates.json"
    data = xpi(version="0.9.7", update_url=url)
    h = admin.mutating_headers()
    r = await admin.put(f"{URL}/firefox", json=body(data), headers=h)
    assert r.status_code == 200 and r.json()["update_url"] == url, r.text
    assert (await admin.get(URL)).json()["firefox_signed"]["update_url"] == url

    r = await anon.get(f"{URL}/updates.json")
    assert r.json() == {
        "addons": {
            FIREFOX_ID: {
                "updates": [
                    {
                        "version": "0.9.7",
                        "update_link": f"{public}{URL}/firefox.xpi",
                        "update_hash": f"sha256:{hashlib.sha256(data).hexdigest()}",
                    }
                ]
            }
        }
    }
    assert (await admin.delete(f"{URL}/firefox", headers=h)).status_code == 204
    assert (await anon.get(f"{URL}/updates.json")).json()["addons"][FIREFOX_ID]["updates"] == []
