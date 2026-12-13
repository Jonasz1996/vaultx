import logging
import re
import sys

from app.core.context import current_request_id


class _RequestIdFilter(logging.Filter):
    """Zet de request-ID in elke logregel, zodat je een fout terugvindt via de X-Request-ID."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id.get()
        return True


# Parameters in een adres die zelf een sleutel zijn, of samen met een id toegang geven:
# - access_token: de Bitwarden-apps op /notifications/hub?access_token=...
# - code: inloggen met apparaat (/api/auth-requests/<id>/response?code=), de OIDC-code van Authentik
#   (/auth/callback?code=) en de code van Bitwarden-SSO;
# - token: de aanvraag-id op /notifications/anonymous-hub?Token=...;
# - state: hoort bij de code van een OIDC-login;
# - ssotoken: wat de Bitwarden-apps van /identity/sso/prevalidate meesturen naar authorize.
_SECRET_PARAMS = ("access_token", "code", "token", "state", "ssotoken")
# Wat je typt of kiest om te zoeken (backlog 231): Links (q, tag), gebruikers en de kluizen van de
# instantie (q), de catalogus (q) en de herstellink (search: naam of e-mailadres in Authentik).
_CONTENT_PARAMS = ("q", "search", "tag")
# Enkel als echte parameter (na ? of &): code_challenge= of ?response_type=code blijven staan.
_PARAM_RE = re.compile(
    r"(?<=[?&])((?:" + "|".join(_SECRET_PARAMS + _CONTENT_PARAMS) + r")=)[^&\s\"#]+", re.IGNORECASE
)
# /icons/<domein>/icon.png: de Bitwarden-apps en de webkluis vragen een pictogram per site in je kluis
# en je links; het domein zegt welke sites dat zijn (backlog 231).
_ICON_RE = re.compile(r"(?<=/icons/)[^/\s?\"#]+(?=/icon\.png)")


def _scrub(value: object) -> object:
    if not isinstance(value, str):
        return value
    if "=" in value:
        value = _PARAM_RE.sub(r"\1***", value)
    if "/icons/" in value:
        value = _ICON_RE.sub("***", value)
    return value


class _RedactTokenFilter(logging.Filter):
    """uvicorn logt bij elk verzoek het pad met de query. Codes en tokens daarin (zie _SECRET_PARAMS)
    horen niet in de logs: ze worden ``***`` (backlog 220; eerst enkel access_token, bugfix 8/12).
    Zoektermen en de domeinen van pictogrammen ook (backlog 231): wat je zoekt, zegt wat je hebt.

    Het token wordt in de argumenten zelf vervangen: de AccessFormatter van uvicorn pakt de vijf
    argumenten van een toegangsregel uit (client, methode, pad, versie, status). Ze wissen gaf bij
    elke GET /notifications/hub?access_token=... een "Logging error" met traceback (bugfix 8/12)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _scrub(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_scrub(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _scrub(v) for k, v in record.args.items()}
        return True


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_RequestIdFilter())
    logging.basicConfig(
        level=level.upper(),
        handlers=[handler],
        format="%(asctime)s %(levelname)s [%(request_id)s] %(name)s %(message)s",
    )
    for name in ("uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).addFilter(_RedactTokenFilter())
