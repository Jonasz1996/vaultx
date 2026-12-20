"""Backlog 263: een notitie publiceren via een geheime link (plugin notities-publiceren, standaard uit)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select, update

from app.core.db import get_sessionmaker
from app.core.i18n import translate
from app.models import User, VaultNotePublication
from app.services import note_publish
from tests.conftest import PUBLIC_URL
from tests.test_link_archive import _plugins
from tests.test_notes import note
from tests.test_vault import enroll

HTML = '<h2 data-heading="stappen">Stappen</h2><p>Eerst <strong>back-up</strong>, dan updaten.</p>'


async def _note(c, account, title: str = "Runbook", body: str = "# Runbook") -> dict:
    r = await c.post_json("/api/v1/me/notes", note(account, title, body))
    assert r.status_code == 201, r.text
    return r.json()


async def _publish(c, note_id: str, **extra) -> dict:
    data = {"note_id": note_id, "title": "Runbook", "html": HTML, **extra}
    r = await c.post_json("/api/v1/me/notes/publications", data)
    assert r.status_code == 201, r.text
    return r.json()


async def _put(c, pub_id: str, **data):
    return await c.put(
        f"/api/v1/me/notes/publications/{pub_id}",
        json={"title": "Runbook", "html": HTML, **data},
        headers=c.mutating_headers(),
    )


def _token(url: str) -> str:
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}" == PUBLIC_URL
    assert parts.path == "/gepubliceerd" and not parts.query
    return parts.fragment


async def _open(anon, token: str):
    return await anon.post("/api/v1/gepubliceerd", json={"token": token})


async def _audit(admin, action: str) -> list[dict]:
    r = await admin.get("/api/v1/audit", params={"action": action, "limit": 50})
    assert r.status_code == 200, r.text
    return [e for e in r.json()["items"] if e["action"] == action]


async def _set(pub_id: str, **values) -> None:
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultNotePublication).where(VaultNotePublication.id == pub_id).values(**values)
        )
        await db.commit()


async def test_off_by_default(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    n = await _note(c, account)
    r = await c.post_json("/api/v1/me/notes/publications", {"note_id": n["id"], "title": "x", "html": HTML})
    assert r.status_code == 404
    assert (await c.get("/api/v1/me/notes/publications")).status_code == 404
    anon = await make_client()
    assert (await _open(anon, "a" * 43)).status_code == 404
    # De notities zelf werken gewoon (de router van publiceren staat ervoor).
    assert (await c.get(f"/api/v1/me/notes/{n['id']}/versions")).status_code == 200


async def test_publish_update_new_link_and_unpublish(make_client, admin):
    await _plugins(admin, notities_publiceren=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    n = await _note(c, account, "Geheime titel in de kluis")

    created = await _publish(c, n["id"], title="  Runbook   back-ups ", days=7)
    pub = created["publication"]
    assert pub["note_id"] == n["id"] and pub["title"] == "Runbook back-ups"
    assert pub["size"] == len(HTML.encode())
    assert pub["expired"] is False and pub["open_count"] == 0 and pub["last_opened_at"] is None
    expires = datetime.fromisoformat(pub["expires_at"])
    assert abs(expires - (datetime.now(UTC) + timedelta(days=7))) < timedelta(minutes=1)
    token = _token(created["url"])
    assert len(token) >= 40

    # Enkel een hash in de database; het token, de titel en de tekst staan nooit in de auditlog.
    async with get_sessionmaker()() as db:
        row = await db.scalar(select(VaultNotePublication))
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in repr(vars(row))
    [entry] = await _audit(admin, "vault.note.publish")
    assert entry["details"] == {"dagen": 7, "grootte": len(HTML.encode())}
    assert entry["target_id"] == n["id"]
    for secret in (token, "Runbook", "back-up"):
        assert secret not in str(entry)

    anon = await make_client()
    r = await _open(anon, token)
    assert r.status_code == 200, r.text
    assert "noindex" in r.headers["x-robots-tag"]
    assert r.headers["cache-control"] == "no-store, no-transform"
    assert r.headers["referrer-policy"] == "no-referrer"
    body = r.json()
    assert body["title"] == "Runbook back-ups" and body["html"] == HTML
    assert set(body) == {"title", "html", "updated_at", "expires_at"}
    assert "jonas" not in r.text.lower() and n["id"] not in r.text

    # Een tweede keer dezelfde notitie publiceren kan niet: Bijwerken of Nieuwe link.
    r = await c.post_json("/api/v1/me/notes/publications", {"note_id": n["id"], "title": "x", "html": HTML})
    assert r.status_code == 409

    [listed] = (await c.get("/api/v1/me/notes/publications")).json()
    assert listed["open_count"] == 1 and listed["last_opened_at"] is not None

    # Bijwerken: zelfde link, nieuwe inhoud en vervaldatum.
    r = await _put(c, pub["id"], title="Runbook v2", html="<p>Nieuw</p>", days=365)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Runbook v2" and r.json()["size"] == len(b"<p>Nieuw</p>")
    assert datetime.fromisoformat(r.json()["expires_at"]) - datetime.now(UTC) > timedelta(days=364)
    body = (await _open(anon, token)).json()
    assert body["title"] == "Runbook v2" and body["html"] == "<p>Nieuw</p>"
    [entry] = await _audit(admin, "vault.note.publish.update")
    assert entry["details"] == {"dagen": 365, "grootte": 12}

    # Nieuwe link: de oude werkt niet meer, de teller begint opnieuw.
    r = await c.post_json(f"/api/v1/me/notes/publications/{pub['id']}/link", {})
    assert r.status_code == 200, r.text
    fresh = _token(r.json()["url"])
    assert fresh != token and r.json()["publication"]["open_count"] == 0
    assert (await _open(anon, token)).status_code == 404
    assert (await _open(anon, fresh)).json()["title"] == "Runbook v2"
    [entry] = await _audit(admin, "vault.note.publish.link")
    assert fresh not in str(entry) and token not in str(entry)

    assert (await c.delete_(f"/api/v1/me/notes/publications/{pub['id']}")).status_code == 204
    assert (await _open(anon, fresh)).status_code == 404
    assert (await c.get("/api/v1/me/notes/publications")).json() == []
    [entry] = await _audit(admin, "vault.note.unpublish")
    assert entry["details"] == {"geopend": 1, "verlopen": False}


async def test_checks_on_the_page(make_client, admin):
    await _plugins(admin, notities_publiceren=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    n = await _note(c, account)
    base = {"note_id": n["id"], "title": "Runbook"}

    for bad in (
        "<p>x</p><script>alert(1)</script>",
        "<p>x</p><IFRAME src='https://example.org'></iframe>",
        "<style>body{display:none}</style>",
        "<form action='https://example.org'><p>x</p></form>",
    ):
        r = await c.post_json("/api/v1/me/notes/publications", {**base, "html": bad})
        assert r.status_code == 422, bad
    # Tekst over HTML (zoals in een codeblok) is gewoon tekst.
    ok = "<pre><code>&lt;script&gt;alert(1)&lt;/script&gt; &lt;iframe&gt;</code></pre>"
    r = await c.post_json("/api/v1/me/notes/publications", {**base, "html": ok})
    assert r.status_code == 201, r.text
    pub_id = r.json()["publication"]["id"]

    assert (await _put(c, pub_id, title="   ")).status_code == 422
    assert (await _put(c, pub_id, days=2)).status_code == 422
    # De grens telt bytes: 400.001 keer "é" is minder dan 800.000 tekens, maar meer dan 800.000 bytes.
    r = await _put(c, pub_id, html="é" * 400_001)
    assert r.status_code == 422 and "te groot" in r.json()["detail"]
    assert (await _put(c, pub_id, html="é" * 399_999)).status_code == 200

    anon = await make_client()
    for wrong in ("a" * 43, "kort", "met spatie " * 4):
        r = await _open(anon, wrong)
        assert r.status_code in (404, 422), (wrong, r.text)
    assert (await _open(anon, "a" * 43)).json()["detail"] == translate("nl", note_publish.UNKNOWN)


async def test_only_own_notes_and_publications(make_client, admin):
    await _plugins(admin, notities_publiceren=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    n = await _note(c, account)
    pub = (await _publish(c, n["id"]))["publication"]

    other = await make_client()
    await enroll(other, "piet")
    r = await other.post_json(
        "/api/v1/me/notes/publications", {"note_id": n["id"], "title": "x", "html": HTML}
    )
    assert r.status_code == 404
    assert (await other.get("/api/v1/me/notes/publications")).json() == []
    assert (await _put(other, pub["id"])).status_code == 404
    assert (await other.post_json(f"/api/v1/me/notes/publications/{pub['id']}/link", {})).status_code == 404
    assert (await other.delete_(f"/api/v1/me/notes/publications/{pub['id']}")).status_code == 404
    assert len((await c.get("/api/v1/me/notes/publications")).json()) == 1


async def test_trash_expiry_owner_and_plugin(make_client, admin):
    await _plugins(admin, notities_publiceren=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    n = await _note(c, account)
    created = await _publish(c, n["id"])
    pub, token = created["publication"], _token(created["url"])
    anon = await make_client()

    # In de prullenbak: niet zichtbaar; terugzetten maakt de pagina weer zichtbaar.
    assert (await c.post_json(f"/api/v1/me/notes/{n['id']}/trash", {})).status_code == 200
    assert (await _open(anon, token)).status_code == 404
    other = await _note(c, account, "Ander")
    assert (await c.post_json(f"/api/v1/me/notes/{other['id']}/trash", {})).status_code == 200
    r = await c.post_json(
        "/api/v1/me/notes/publications", {"note_id": other["id"], "title": "x", "html": HTML}
    )
    assert r.status_code == 422 and "prullenbak" in r.json()["detail"]
    assert (await c.post_json(f"/api/v1/me/notes/{n['id']}/restore", {})).status_code == 200
    assert (await _open(anon, token)).status_code == 200

    # Verlopen: 410, tot de eigenaar bijwerkt (met een nieuwe vervaldatum).
    await _set(pub["id"], expires_at=datetime.now(UTC) - timedelta(minutes=1))
    r = await _open(anon, token)
    assert r.status_code == 410 and r.json()["detail"] == translate("nl", note_publish.EXPIRED)
    [listed] = (await c.get("/api/v1/me/notes/publications")).json()
    assert listed["expired"] is True
    assert (await _put(c, pub["id"], days=1)).status_code == 200
    assert (await _open(anon, token)).status_code == 200

    # Een uitgeschakeld account publiceert niets meer.
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.oidc_subject == "jonas").values(is_active=False))
        await db.commit()
    assert (await _open(anon, token)).status_code == 404
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.oidc_subject == "jonas").values(is_active=True))
        await db.commit()
    assert (await _open(anon, token)).status_code == 200

    # Plugin uit: de pagina is weg (de publicatie blijft bewaard tot de plugin weer aan staat).
    await _plugins(admin, notities_publiceren=False)
    assert (await _open(anon, token)).status_code == 404
    await _plugins(admin, notities_publiceren=True)
    assert (await _open(anon, token)).status_code == 200

    # Definitief verwijderen haalt de publicatie mee weg.
    assert (await c.delete_(f"/api/v1/me/notes/{n['id']}")).status_code == 204
    assert (await c.get("/api/v1/me/notes/publications")).json() == []
    assert (await _open(anon, token)).status_code == 404
