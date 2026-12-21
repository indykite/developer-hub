# Copyright (c) 2026 IndyKite
"""Make the fleet's modules and the test rig importable when pytest runs from the fleet directory."""

import sys
from pathlib import Path

_FLEET = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_FLEET))
# The rig that runs the fleet behind stand-in gateways lives beside the tests, not among them.
sys.path.insert(0, str(_FLEET / "testing"))
