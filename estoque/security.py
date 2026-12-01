"""JWT HS256 validation for requests forwarded by the Group 5 gateway."""
import os
import jwt
from jwt.exceptions import InvalidTokenError

ALLOWED_ROLES = ("OPERATOR", "ENGINEER", "MANAGER", "ADMIN")


def jwt_auth_enabled():
    return bool(os.getenv("JWT_SECRET", "").strip())


def verify_bearer_token(header):
    secret = os.getenv("JWT_SECRET", "")
    if not secret.strip() or not header:
        return False
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return False
    options = {"require": ["exp", "tipo", "role"]}
    kwargs = {"algorithms": ["HS256"], "options": options}
    audience = os.getenv("JWT_AUDIENCE", "").strip()
    issuer = os.getenv("JWT_ISSUER", "").strip()
    if audience:
        kwargs["audience"] = audience
    else:
        options["verify_aud"] = False
    if issuer:
        kwargs["issuer"] = issuer
    try:
        claims = jwt.decode(parts[1], secret, **kwargs)
    except (InvalidTokenError, TypeError, OverflowError):
        return False

    return (
        type(claims["exp"]) in (int, float)
        and claims["tipo"] == "access"
        and claims["role"] in ALLOWED_ROLES
    )
