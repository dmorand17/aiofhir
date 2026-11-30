"""Shared test doubles and fixtures data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"
# A CapabilityStatement listing the usual patient-compartment types with a
# `patient` search parameter, plus Medication (no patient) and Practitioner (read only).
STATEMENT: dict[str, Any] = json.loads((FIXTURES / "capability-statement.json").read_text())


class StaticToken:
    """A token provider that always hands out the same access token."""

    def __init__(self, value: str = "token") -> None:
        self.value = value

    async def get(self) -> str:
        return self.value

    async def refresh(self, stale: str | None = None) -> str:
        return self.value


def bundle(*resources: dict[str, Any], next_url: str | None = None) -> dict[str, Any]:
    """A searchset Bundle of `resources`, with a `next` link when given."""
    body: dict[str, Any] = {
        "resourceType": "Bundle",
        "entry": [{"resource": resource} for resource in resources],
    }
    if next_url is not None:
        body["link"] = [{"relation": "next", "url": next_url}]
    return body
