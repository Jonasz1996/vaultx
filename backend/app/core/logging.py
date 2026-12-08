import logging
import re
import sys

from app.core.context import current_request_id


class _RequestIdFilter(logging.Filter):
    """Zet de request-ID in elke logregel, zodat je een fout terugvindt via de X-Request-ID."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id.get()
        return True


_TOKEN_RE = re.compile(r"(access_token=)[^&\s\"]+")


def _scrub(value: object) -> object:
    if isinstance(value, str) and "access_token=" in value:
        return _TOKEN_RE.sub(r"\1***", value)
    return value


class _RedactTokenFilter(logging.Filter):
    """De Bitwarden-apps zetten hun access token in de URL van de notificatie-hub
    (?access_token=...); uvicorn logt die URL. Het token hoort niet in de logs.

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
