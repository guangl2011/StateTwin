"""Service configuration (I06-2, REQ-SVC-02, REQ-SRC-03).

Credentials come from the environment and nowhere else: `from_env` is a
pure function over a mapping, so the process environment is the only
side-effectful caller. A token read from `STATETWIN_AUTH_TOKEN` turns
bearer authentication on; an absent variable leaves it off, which the
server permits only for loopback binds (REQ-SVC-02's "unless it is
bound to the local machine").
"""

from __future__ import annotations

import os
from dataclasses import dataclass

AUTH_TOKEN_ENV = "STATETWIN_AUTH_TOKEN"


@dataclass(frozen=True)
class ServiceConfig:
    """Where the service listens and what it requires from callers."""

    host: str
    port: int
    auth_token: str | None

    @classmethod
    def from_env(
        cls,
        environ: dict[str, str] | None = None,
        host: str = "127.0.0.1",
        port: int = 8080,
    ) -> ServiceConfig:
        """Read the configuration; `environ=None` means the process environment."""
        source = os.environ if environ is None else environ
        token = source.get(AUTH_TOKEN_ENV) or None
        return cls(host=host, port=port, auth_token=token)


def from_env(
    environ: dict[str, str] | None = None,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> ServiceConfig:
    """Module-level alias of `ServiceConfig.from_env`."""
    return ServiceConfig.from_env(environ=environ, host=host, port=port)
