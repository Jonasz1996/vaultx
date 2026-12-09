"""ETag en If-None-Match voor lijsten die een client al heeft (backlog 223 en 225)."""

from fastapi import Request, Response, status

NOT_MODIFIED = {304: {"description": "Niets veranderd sinds de ETag in If-None-Match"}}


def etag_matches(request: Request, tag: str) -> bool:
    """If-None-Match, met de zwakke vergelijking van RFC 9110 (W/ telt niet mee)."""
    given = request.headers.get("if-none-match")
    if not given:
        return False
    wanted = tag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == wanted for t in given.split(","))


def not_modified(tag: str, cache_control: str = "no-store") -> Response:
    return Response(
        status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": tag, "Cache-Control": cache_control}
    )
