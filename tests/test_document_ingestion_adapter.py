from unittest.mock import Mock

import pytest

from cossse.adapters import CollectorAdapter, DocumentIngestionAdapter
from cossse.flow import DispositionStatus, Flow, Meaning


@pytest.mark.parametrize("source_fields", [{}, {"source": None}, {"source": "publication-42"}])
def test_ingestion_passes_native_document_and_report_unchanged(source_fields):
    document = object()
    report = {"execution": {"status": "success"}, "data": {"raw": b"\x00\xff"}}
    ingest = Mock(return_value=report)
    collect = Mock()
    meaning = Meaning(body={
        "need": "ingest_document", "domain_path": "example/domain",
        "document": document, "store": False, "requester": "consumer",
        **source_fields,
    })
    result = Flow().encounter(meaning, [CollectorAdapter(collect), DocumentIngestionAdapter(ingest)])
    assert result.status is DispositionStatus.CLAIMED
    assert result.aligned_count == 1
    collect.assert_not_called()
    ingest.assert_called_once_with(
        "example/domain", document, source=source_fields.get("source"),
        store=False, requester="consumer",
    )
    assert ingest.call_args.args[1] is document
    feedback = result.feedback[0]
    assert feedback.caused_by == meaning.meaning_id
    assert feedback.body == {
        "experience": "capability_attempt", "capability": "ingest_document",
        "outcome": report,
    }
    assert feedback.body["outcome"] is report


def test_collection_remains_exclusive_when_both_boundaries_present():
    collect = Mock(return_value={"execution": {"status": "success"}})
    ingest = Mock()
    result = Flow().encounter(
        Meaning(body={"need": "collect", "domain_path": "example/domain", "source": "42"}),
        [DocumentIngestionAdapter(ingest), CollectorAdapter(collect)],
    )
    assert result.status is DispositionStatus.CLAIMED
    assert result.aligned_count == 1
    collect.assert_called_once_with("example/domain", "42", True, None)
    ingest.assert_not_called()
    assert result.feedback[0].body["capability"] == "collect"


@pytest.mark.parametrize("body", [
    {"need": "ingest_document", "domain_path": "example/domain"},
    {"need": "ingest_document", "document": object()},
    {"need": "ingest_document", "domain_path": " ", "document": object()},
    {"need": "ingest_document", "domain_path": "example/domain", "document": None},
    {"need": "ingest_document", "domain_path": "example/domain", "document": object(), "source": 42},
    {"need": "other", "domain_path": "example/domain", "document": object()},
])
def test_unusable_or_unrelated_meanings_are_not_claimed(body):
    ingest = Mock()
    result = Flow().encounter(Meaning(body=body), [DocumentIngestionAdapter(ingest)])
    assert result.status is DispositionStatus.UNCLAIMED
    ingest.assert_not_called()


def test_failed_native_report_is_still_experience():
    report = {"execution": {"status": "failed"}, "data": {"raw": b"original"}}
    ingest = Mock(return_value=report)
    result = Flow().encounter(
        Meaning(body={"need": "ingest_document", "domain_path": "unknown", "document": object()}),
        [DocumentIngestionAdapter(ingest)],
    )
    assert result.status is DispositionStatus.CLAIMED
    ingest.assert_called_once()
    assert ingest.call_args.kwargs == {"source": None, "store": True, "requester": None}
    assert result.feedback[0].body["outcome"] is report
