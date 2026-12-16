"""Reviewed operating context and supported Console actions for the local agent."""

import copy
import hashlib
from pathlib import Path

from labkit.errors import ServiceError

from .actions import descriptors

DOCS = "https://github.com/shc0507/dobot_mg400/blob/main/docs/agent-connect/"
REVIEWED_DOCUMENTS = {
    "project-knowledge.md": "709985dc220cb8eb0b436c2b7e578a1206f6b3a358abeeb2ba9b46a9360793c2",
    "communication-contract.md": "8a83752bd04ead64bcc9d64a0b67aa8d934f778571de6151e4f625f985e8b44e",
}


class ConsoleAdaptation:
    """Load human-reviewed guides once; runtime checks never rewrite the connector."""

    def __init__(self, root=None):
        root = Path(root) if root is not None else Path(__file__).resolve().parents[3]
        self.knowledge = ""
        self.problem = ""
        self.documents = {}
        self.actions = {item["id"]: item for item in descriptors()}
        for name, expected in REVIEWED_DOCUMENTS.items():
            path = "docs/agent-connect/" + name
            try:
                text = (root / path).read_text(encoding="utf-8")
                digest = hashlib.sha256(text.encode()).hexdigest()
            except (OSError, UnicodeError):
                text, digest = "", None
            self.documents[name] = {"path": path, "digest": digest}
            if digest != expected:
                self.problem = (
                    "The integration guides changed or are missing. Ask your coding agent to "
                    "read both guides, update this adapter, and test it before sending commands."
                )
            if name == "project-knowledge.md":
                self.knowledge = text

    def status(self):
        return {
            "status": "update_required" if self.problem else "ready",
            "message": self.problem
            or "Reviewed project rules loaded. Live formats are checked before each instruction.",
            "project_knowledge": dict(self.documents["project-knowledge.md"]),
            "communication_contract": dict(self.documents["communication-contract.md"]),
            "documents": [
                {"title": "Adaptation guide", "url": DOCS + "README.md"},
                {"title": "Project knowledge", "url": DOCS + "project-knowledge.md"},
                {"title": "Communication contract", "url": DOCS + "communication-contract.md"},
            ],
        }

    def context(self, catalog):
        if self.problem:
            raise ServiceError(409, self.problem)
        for action in catalog["actions"]:
            known = self.actions.get(action["id"])
            if known is None or any(
                action.get(key) != known.get(key)
                for key in ("revision", "device", "params", "defaults")
            ):
                raise ServiceError(
                    409,
                    "The Console action definitions changed. Ask your coding agent to update "
                    "the local adapter using the integration guides. No command was sent.",
                )
        return self.knowledge

    def public(self):
        return copy.deepcopy(self.status())
