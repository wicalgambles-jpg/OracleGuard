"""Offline checks for assertions on multi-solution contracts."""

from .audit import audit
from .contracts import ContractError

__all__ = ["ContractError", "audit"]
__version__ = "0.3.0"
