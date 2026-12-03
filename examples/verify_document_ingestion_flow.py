"""Deterministic native Collector integration; run explicitly with pytest.

Requires Collector revision ece9cf7a806e6b11648184eb7433dc76b739fc1b.
Synthetic PDF is a test fixture, not an official government publication.
Only retrieval is blocked/substituted; parsing and Memory are real.
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pymupdf
import pytest

from collector.collect import collect, ingest_document
from collector.contracts.document import Document
from cossse.adapters import CollectorAdapter, DocumentIngestionAdapter
from cossse.adapters.memory import MemoryAdapter
from cossse.flow import DispositionStatus, Flow, Meaning
from cossse.memory import Memory

DOMAIN = "games/chance/lottery/kerala"
RETRIEVE = "collector.domains.games.chance.lottery.kerala.connector.Connector.retrieve"


def acquired_document():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72),
            "AKSHAYA LOTTERY NO. AK-001 DRAW\n"
            "held on 01/12/2026\n"
            "1st Prize Rs :10000000/-\n"
            "1) AB 123456 (ERNAKULAM)\n"
            "9th Prize-Rs :100/-\n"
            "0072\n0254\n"
            "The prize winners are advised to verify the result.")
        raw = pdf.tobytes()
    return Document(
        id="fixture-publication",
        source_url="https://example.invalid/publication/fixture",
        retrieved_at=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
        content=raw,
        run_id="acquisition-fixture",
        connector_id="human-assisted-download",
        content_type="application/pdf",
        metadata={"acquisition_method": "human-assisted", "location": "fixture.pdf"},
    )


@pytest.mark.parametrize("source", [None, "known-publication"])
def test_native_ingestion_and_memory_restart(tmp_path, source):
    document = acquired_document()
    flow = Flow()
    path = tmp_path / "memory.db"
    need = Meaning(body={"need": "ingest_document", "domain_path": DOMAIN,
                         "document": document, "source": source, "store": False,
                         "requester": "integration-test"})
    with patch(RETRIEVE, side_effect=AssertionError("unexpected retrieval")) as retrieve:
        with Memory(path) as memory:
            adapters = [CollectorAdapter(collect), DocumentIngestionAdapter(ingest_document),
                        MemoryAdapter(memory)]
            result = flow.encounter(need, adapters)
            assert result.status is DispositionStatus.CLAIMED
            assert result.aligned_count == 1
            experience = result.feedback[0]
            report = experience.body["outcome"]
            assert experience.caused_by == need.meaning_id
            assert report["execution"]["status"] == "success"
            assert report["execution"]["input_mode"] == "pre_acquired_document"
            assert report["request"]["source"] == source
            assert report["request"]["requester"] == "integration-test"
            assert report["data"]["parsed"]["first_prize"] == "AB 123456"
            assert report["data"]["raw"] == document.content
            assert report["metadata"]["source_url"] == document.source_url
            provenance = report["metadata"]["document"]
            assert provenance["id"] == document.id
            assert provenance["run_id"] == document.run_id
            assert provenance["connector_id"] == document.connector_id
            assert provenance["retrieved_at"] == document.retrieved_at.isoformat()
            assert provenance["metadata"] == document.metadata
            assert report["provenance"]["run_id"] != document.run_id
            preserved = flow.encounter(experience, adapters)
            assert preserved.status is DispositionStatus.CLAIMED
        retrieve.assert_not_called()
    with Memory(path) as memory:
        adapter = MemoryAdapter(memory)
        found = flow.encounter(Meaning(body={"need": "discover_preserved_experiences"}), [adapter])
        assert found.status is DispositionStatus.CLAIMED
        receipts = found.feedback[0].body["receipts"]
        assert len(receipts) == 1
        recalled = flow.encounter(Meaning(body={"need": "recall_preserved_experience",
                                               "memory_id": receipts[0]["memory_id"]}), [adapter])
        assert recalled.status is DispositionStatus.CLAIMED
        assert recalled.feedback[0].body["value"] == {
            "meaning_id": experience.meaning_id, "created_at": experience.created_at,
            "relevant_until": experience.relevant_until, "caused_by": experience.caused_by,
            "body": experience.body,
        }


def test_native_collection_still_retrieves_and_parses():
    document = acquired_document()
    with patch(RETRIEVE, return_value=document) as retrieve:
        result = Flow().encounter(
            Meaning(body={"need": "collect", "domain_path": DOMAIN,
                          "source": "fixture-source", "store": False}),
            [CollectorAdapter(collect), DocumentIngestionAdapter(ingest_document)],
        )
    retrieve.assert_called_once_with("fixture-source")
    assert result.status is DispositionStatus.CLAIMED
    assert result.aligned_count == 1
    report = result.feedback[0].body["outcome"]
    assert result.feedback[0].body["capability"] == "collect"
    assert report["execution"]["status"] == "success"
    assert report["execution"]["input_mode"] == "connector_retrieval"
    assert report["data"]["raw"] == document.content
    assert report["data"]["parsed"]["first_prize"] == "AB 123456"


def test_native_failure_preserves_acquisition_evidence(tmp_path):
    document = acquired_document()
    with patch(RETRIEVE, side_effect=AssertionError("unexpected retrieval")) as retrieve:
        result = Flow().encounter(
            Meaning(body={"need": "ingest_document", "domain_path": "unknown/domain",
                          "document": document, "store": False}),
            [DocumentIngestionAdapter(ingest_document)],
        )
    retrieve.assert_not_called()
    assert result.status is DispositionStatus.CLAIMED
    experience = result.feedback[0]
    report = experience.body["outcome"]
    assert report["execution"]["status"] == "failed"
    assert report["request"]["source"] is None
    assert report["data"]["raw"] == document.content
    assert report["metadata"]["document"]["metadata"] == document.metadata
    with Memory(tmp_path / "failure.db") as memory:
        saved = Flow().encounter(experience, [MemoryAdapter(memory)])
        assert saved.status is DispositionStatus.CLAIMED
        value = memory.recall(saved.feedback[0].body["memory_id"])
        assert value["body"] == experience.body
