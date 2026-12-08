"""Backlog 200: actieve Authentik-gebruikers zonder tweede factor (enkel lezen, enkel beheerders)."""

from __future__ import annotations

NO_PERMISSION = "You do not have permission to perform this action."


def _people(ak) -> dict[str, int]:
    pk = {name: ak.add_person(name) for name in ("jonas", "akadmin", "bob", "carol", "eve", "oud")}
    ak.users[pk["jonas"]].update(name="Jonas", is_superuser=True, last_login="2026-12-08T09:00:00.123456Z")
    ak.users[pk["akadmin"]].update(name="authentik Default Admin", is_superuser=True)
    ak.users[pk["oud"]]["is_active"] = False
    ak.users[1001] = {
        "pk": 1001,
        "username": "ak-outpost-ldap",
        "type": "internal_service_account",
        "is_active": True,
    }
    ak.add_device(pk["jonas"], "totp")
    ak.add_device(pk["jonas"], "static")
    ak.add_device(pk["carol"], "webauthn", name="YubiKey")
    ak.add_device(pk["bob"], "static")  # enkel herstelcodes
    ak.add_device(pk["eve"], "totp", confirmed=False)  # inschrijving niet afgemaakt
    return pk


async def test_users_without_second_factor_admins_first(admin, make_client, fake_authentik):
    pk = _people(fake_authentik)
    r = await admin.get("/api/v1/authentik-mfa")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authentik"] and data["error"] is None and data["missing_rights"] == []
    # Actief en geen serviceaccount: jonas, akadmin, bob, carol, eve.
    assert data["checked"] == 5 and data["with_mfa"] == 2
    assert [u["username"] for u in data["without"]] == ["akadmin", "bob", "eve"]
    akadmin, bob, eve = data["without"]
    assert akadmin["is_superuser"] and akadmin["name"] == "authentik Default Admin"
    assert akadmin["link"].endswith(f"/if/admin/#/identity/users/{pk['akadmin']}")
    assert bob["recovery_only"] and not bob["unconfirmed"]
    assert eve["unconfirmed"] and not eve["recovery_only"]
    assert data["kinds"] == {"TOTP": 1, "WebAuthn": 1}
    assert not data["truncated"]
    # Een gewone gebruiker ziet dit niet.
    member = await make_client()
    await member.login("bob")
    assert (await member.get("/api/v1/authentik-mfa")).status_code == 403


async def test_missing_rights_are_named_instead_of_a_wrong_list(admin, fake_authentik):
    """Zonder leesrecht laat Authentik toestellen stil weg: VaultX toont dan geen lijst."""
    ak = fake_authentik
    _people(ak)
    ak.forbidden = {"GET /authenticators/admin/webauthn/", "GET /authenticators/admin/sms/"}
    # Een soort die deze versie van Authentik niet kent (404), is geen ontbrekend recht.
    ak.fail["GET /authenticators/admin/email/"] = (404, {"detail": "Not found."})
    data = (await admin.get("/api/v1/authentik-mfa")).json()
    assert data["missing_rights"] == [
        "authentik_stages_authenticator_webauthn.view_webauthndevice",
        "authentik_stages_authenticator_sms.view_smsdevice",
    ]
    assert data["without"] == [] and data["checked"] == 0 and "stil weg" in data["error"]

    ak.forbidden = {"GET /core/users/"}
    data = (await admin.get("/api/v1/authentik-mfa")).json()
    assert data["missing_rights"] == ["authentik_core.view_user"]

    # Een token van een superuser mag alles: geen controle per soort nodig.
    ak.forbidden = {"GET /authenticators/admin/webauthn/"}
    ak.me["is_superuser"] = True
    data = (await admin.get("/api/v1/authentik-mfa")).json()
    assert data["missing_rights"] == [] and data["checked"] == 5
    assert not any("/authenticators/admin/webauthn/" in str(r.url) for r in ak.requests[-8:])


async def test_authentik_down_gives_a_message(admin, fake_authentik):
    fake_authentik.down = True
    data = (await admin.get("/api/v1/authentik-mfa")).json()
    assert not data["authentik"] and "niet bereikbaar" in data["error"]


def test_classify_devices():
    from app.services.authentik_mfa import classify

    def dev(model: str, confirmed: bool = True) -> dict:
        return {"type": model, "confirmed": confirmed}

    assert classify([]) == ([], False, False)
    assert classify([dev("authentik_stages_authenticator_static.StaticDevice")]) == ([], True, False)
    assert classify(
        [
            dev("authentik_stages_authenticator_duo.DuoDevice"),
            dev("authentik_stages_authenticator_email.EmailDevice"),
            dev("authentik_stages_authenticator_sms.SMSDevice", confirmed=False),
        ]
    ) == (["Duo", "e-mail"], False, True)
    # Google Device Trust is geen tweede factor; een onbekende nieuwe soort wel.
    gdtc = dev("authentik_stages_authenticator_endpoint_gdtc.EndpointDevice")
    assert classify([gdtc]) == ([], False, False)
    assert classify([dev("authentik_stages_authenticator_mobile.MobileDevice")]) == (
        ["MobileDevice"],
        False,
        False,
    )
