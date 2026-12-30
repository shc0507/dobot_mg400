"""Shared API key profiles and signer sessions for the Account workspace."""

from ..account import register
from . import Workspace

WORKSPACE = Workspace(
    id="account",
    order=95,
    title={"en": "Account", "zh": "账户"},
    register=register,
)
