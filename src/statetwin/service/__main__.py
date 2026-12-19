"""The service's command-line entrypoint (I06-8, REQ-REL-01).

`python -m statetwin.service` starts the read-only service. The container
image's entrypoint is exactly this command, so what runs in the container
is what the REQ-SVC-01 tests prove.

I06-1 shipped the service and its routes; the wiring to the engine's
persisted state lands with the later I06 tasks. Until then the process
starts with an honest empty store: every route answers, every answer is
an empty list — never a made-up asset or a stale estimate (AGENTS.md
rule 6, abstain instead of guessing).
"""

from __future__ import annotations

import argparse
import os

from statetwin.service import TwinStore, serve


class EmptyStore:
    """A store with nothing in it yet: every read returns an empty list."""

    def assets(self) -> list:
        return []

    def estimates(self, asset_id: str) -> list:
        return []

    def forecasts(self, asset_id: str) -> list:
        return []

    def margins(self, asset_id: str) -> list:
        return []

    def events(self) -> list:
        return []

    def models(self) -> list:
        return []


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m statetwin.service", description="Run the read-only StateTwin service."
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="interface to bind (container: 0.0.0.0)"
    )
    parser.add_argument("--port", type=int, default=8080, help="port to listen on")
    args = parser.parse_args(argv)

    store: TwinStore = EmptyStore()
    host = os.environ.get("STATETWIN_HOST", args.host)
    port = int(os.environ.get("STATETWIN_PORT", args.port))
    # The container entrypoint binds 0.0.0.0; REQ-SVC-02 (authentication
    # unless loopback-only) is enforced at the deployment layer, not here.
    serve(store, host=host, port=port)


if __name__ == "__main__":
    main()
