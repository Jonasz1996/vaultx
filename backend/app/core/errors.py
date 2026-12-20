"""Domeinfouten. Services gooien deze; de API vertaalt ze naar HTTP-statussen."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.i18n import _


class VaultXError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str | None = None) -> None:
        # A text can be a constant marked with N_() (English): translate it here, in the request's language.
        # A text that is already translated stays as it is.
        message = _(message) if message else self.code
        super().__init__(message)
        self.message = message


class NotFoundError(VaultXError):
    status_code = 404
    code = "not_found"


class ConflictError(VaultXError):
    status_code = 409
    code = "conflict"


class PermissionDeniedError(VaultXError):
    status_code = 403
    code = "forbidden"


class AuthenticationError(VaultXError):
    status_code = 401
    code = "unauthenticated"


class TooManyAttemptsError(VaultXError):
    status_code = 429
    code = "too_many_attempts"

    def __init__(self, message: str | None = None, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class InvalidOperationError(VaultXError):
    status_code = 422
    code = "invalid_operation"


class UpstreamError(VaultXError):
    """Een externe dienst (bv. Nginx Proxy Manager) faalde of weigerde."""

    status_code = 502
    code = "upstream_error"


# Backlog 262: de Linkwarden-API van VaultX antwoordt bij een fout zoals Linkwarden ({"response": tekst});
# de Linkwarden-extensie toont die tekst.
LINKWARDEN_PATH = "/api/linkwarden/"


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(VaultXError)
    async def _handle(request: Request, exc: VaultXError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else {}
        if request.url.path.startswith(LINKWARDEN_PATH):
            return JSONResponse(
                status_code=exc.status_code,
                content={"response": exc.message, "error": exc.code},
                headers=headers or None,
            )
        content: dict[str, object] = {"error": exc.code, "detail": exc.message}
        extra = getattr(exc, "extra", None)
        if isinstance(extra, dict):
            content.update({k: v for k, v in extra.items() if k not in content})
        retry = getattr(exc, "retry_after", None)
        if retry is not None:
            headers["Retry-After"] = str(retry)
            content["retry_after"] = retry
        return JSONResponse(
            status_code=exc.status_code,
            content=content,
            headers=headers or None,
        )
