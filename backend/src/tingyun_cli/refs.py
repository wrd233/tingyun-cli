from __future__ import annotations

import re
from dataclasses import dataclass


_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_ITEM_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


class EvidenceRefError(ValueError):
    reason_code = "INVALID_TYPED_REF"


@dataclass(frozen=True)
class EvidenceRef:
    """Canonical UX reference for the existing run_id + item_ref identity."""

    run_id: str
    item_ref: str

    def __post_init__(self) -> None:
        if not _RUN_ID.fullmatch(self.run_id):
            raise EvidenceRefError(
                "run_id must be a non-empty Run identifier using only safe reference characters"
            )
        if not _ITEM_REF.fullmatch(self.item_ref):
            raise EvidenceRefError("item_ref must be a non-empty Run-local reference without path separators")

    @classmethod
    def parse(cls, value: str) -> "EvidenceRef":
        if not isinstance(value, str) or value.count("/") != 1:
            raise EvidenceRefError("typed Evidence Ref must be '<run-id>/<item-ref>'")
        run_id, item_ref = value.split("/", 1)
        return cls(run_id=run_id, item_ref=item_ref)

    def __str__(self) -> str:
        return f"{self.run_id}/{self.item_ref}"
