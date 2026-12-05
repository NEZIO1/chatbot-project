"""Bearer API key authentication.

Each caller (web, postman, evals) has its own key. The database stores only the SHA-256 of the
key, so a leaked database does not leak working keys. The plain key exists once, in the output
of `chatbot criar-chave`.
"""

import hashlib
import logging
import secrets
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ApiClient
from app.db.session import get_session
from app.errors import ProblemError

logger = logging.getLogger(__name__)

KEY_PREFIX = "dck_"

# auto_error=False: FastAPI would answer a missing header with its own error. We want every
# failure to go through `_unauthorized`, so the body is always Problem Details in Portuguese.
# The scheme name matches `securitySchemes` in contracts/openapi.yaml.
_bearer_scheme = HTTPBearer(
    auto_error=False, scheme_name="bearerAuth", description="API key do cliente."
)

_MISSING_CREDENTIALS = (
    "Chave de API ausente ou em formato inválido. Envie o header 'Authorization: Bearer <chave>'."
)
# Same text for unknown and revoked keys: the answer must not reveal whether a key ever existed.
_INVALID_KEY = "Chave de API inválida ou revogada."


def generate_key() -> str:
    """Return a new key: `dck_` plus 32 random bytes in URL-safe base64.

    `secrets` draws from the operating system's CSPRNG. The `random` module is predictable and
    must never be used for credentials.
    """
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """Return the SHA-256 hex digest that is stored in `api_clients.key_hash`.

    A fast hash is enough here, unlike for passwords: the key already has 256 bits of entropy,
    so there is nothing to brute-force.
    """
    return hashlib.sha256(key.encode()).hexdigest()


def _unauthorized(detail: str) -> ProblemError:
    # RFC 9110 requires `WWW-Authenticate` on every 401.
    return ProblemError(401, detail, headers={"WWW-Authenticate": "Bearer"})


def require_client(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_session)],
) -> ApiClient:
    """FastAPI dependency: the active ApiClient that owns the Bearer key, or 401.

    The key is looked up by its hash in the database (indexed, unique column). The comparison
    happens inside Postgres on the digest, never on the key itself, so response time carries no
    information about the key: a timing attack would have to guess the SHA-256 output.
    """
    if credentials is None:
        logger.info("Request rejected: missing or malformed Authorization header")
        raise _unauthorized(_MISSING_CREDENTIALS)

    client = session.scalar(
        select(ApiClient).where(ApiClient.key_hash == hash_key(credentials.credentials))
    )
    if client is None:
        logger.info("Request rejected: unknown API key")
        raise _unauthorized(_INVALID_KEY)
    if not client.ativo:
        logger.info("Request rejected: API key of revoked client %r", client.nome)
        raise _unauthorized(_INVALID_KEY)
    return client
