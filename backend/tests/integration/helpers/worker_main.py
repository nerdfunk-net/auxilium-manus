"""Entry point of the integration-test worker: the normal worker, with the test KDF floor.

``tests/conftest.py`` lowers the credential KDF floor so seeded credentials are cheap to create.
The worker must derive the same key to read them, so it gets the same override before
``core.config`` is imported. Only used by ``helpers/hatchet_worker.py``; never start production
code this way.
"""

from __future__ import annotations

import os
import runpy

from core import crypto_policy

crypto_policy.KDF_ITERATIONS_FLOOR = int(os.environ["KDF_ITERATIONS"])

# The Hatchet SDK starts a child process that re-imports this module; only the parent runs it.
if __name__ == "__main__":
    # The live worker by default; the background-tier worker for the schedule tests.
    runpy.run_module(os.environ.get("ITEST_WORKER_MODULE", "hatchet.worker"), run_name="__main__")
