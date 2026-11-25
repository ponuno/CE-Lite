"""CELite Studio application layer.

The studio is deliberately *not* another optimizer.  It owns the project, run,
task, event and review lifecycle and calls the existing deterministic tools
(``niflod``, ``assets``, ``author``, ``converter``, ``locopt``) through narrow
adapters.

Run it from the repository root::

    py -3.13 -m tools.studio --help

or from ``tools/``::

    py -3.13 -m studio --help
"""

from __future__ import annotations

__version__ = "0.1.0"
SCHEMA_VERSION = 1
PROJECT_FORMAT = "celite-studio-project"
PROJECT_FORMAT_VERSION = 1
