"""Offline checks for Python call compatibility and assertion contracts."""

from .audit import audit
from .contracts import ContractError

__all__ = ["ContractError", "audit"]
__version__ = "1.0.0"
