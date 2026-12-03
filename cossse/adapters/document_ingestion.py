"""Flow boundary for native processing of previously acquired documents.

No acquisition, parsing, or storage policy lives here. The supplied native
document is passed unchanged to the injected ingestion callable.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from cossse.flow import CapabilityResult, Match, Meaning


class DocumentIngestionAdapter:
    """Bridge an ingestion need to a native ingest_document callable.

    The document is a native input object, not a receiver identity. Its
    acquisition provenance belongs to the document; processing provenance
    belongs to the native report. Only the resulting report enters Memory.
    """

    def __init__(self, ingest_document: Callable[..., dict[str, Any]]):
        self._ingest_document = ingest_document

    def recognize(self, meaning: Meaning) -> Match:
        body = meaning.body
        if body.get("need") != "ingest_document":
            return Match(False)
        domain = body.get("domain_path")
        if not isinstance(domain, str) or not domain.strip():
            return Match(False, "Ingestion meaning requires a domain_path.")
        if body.get("document") is None:
            return Match(False, "Ingestion meaning requires a native document.")
        source = body.get("source")
        if source is not None and not isinstance(source, str):
            return Match(False, "Ingestion source must be a string or None.")
        return Match(True, "Meaning requires processing a previously acquired document.")

    def act(self, meaning: Meaning) -> CapabilityResult:
        body = meaning.body
        report = self._ingest_document(
            body["domain_path"],
            body["document"],
            source=body.get("source"),
            store=bool(body.get("store", True)),
            requester=body.get("requester"),
        )
        feedback = Meaning(
            body={
                "experience": "capability_attempt",
                "capability": "ingest_document",
                "outcome": report,
            },
            caused_by=meaning.meaning_id,
        )
        return CapabilityResult(feedback=(feedback,))
