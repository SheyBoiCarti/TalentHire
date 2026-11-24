import json
from uuid import uuid4

import pytest

from app.integrations.ai.ports import Provenance, StructuredResult
from app.modules.evaluation.work_evidence import assess_work_evidence, search_work_evidence
from app.modules.vacancies.criteria import WorkEvidenceConfig, WorkEvidenceCriterion


class Embeddings:
    def embed_documents(self, texts):
        assert all("example.com" not in text for text in texts)
        return [[1.0, 0.0] if "Express" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, text):
        assert text == "Built backend APIs"
        return [1.0, 0.0]


class EvidenceModel:
    def __init__(self, quote, action, work_object):
        self.quote = quote
        self.action = action
        self.work_object = work_object

    def generate_structured_output(self, request, schema):
        requirements, closest, *_ = request.blocks
        assert "Express" in closest.text
        assert "example.com" not in closest.text
        (criterion,) = json.loads(requirements.text)
        assert closest.id == criterion["allowed_passages"][0]
        value = schema.model_validate({"decisions": [{
            "criterion_id": criterion["criterion_id"], "state": "demonstrated",
            "passage_id": closest.id, "quote": self.quote,
            "action": self.action, "object": self.work_object,
        }]})
        return StructuredResult(value, Provenance("test", "local", "fixture", "1", "test"), {})


@pytest.mark.parametrize(("source", "quote", "action", "work_object", "state"), [
    (
        "Shipped authenticated routes with Express for order status.",
        "Shipped authenticated routes with Express for order status.",
        "Shipped", "authenticated routes", "supported",
    ),
    ("Skills: .NET, Express", ".NET, Express", ".NET", "Express", "needs_review"),
    (
        "I never built authenticated routes with Express.",
        "built authenticated routes with Express", "built", "authenticated routes", "needs_review",
    ),
    (
        "Maintained a Windows desktop app in .NET and Express.",
        "Built authenticated routes with Express", "Built", "authenticated routes", "needs_review",
    ),
])
def test_semantic_search_checks_the_selected_quote(source, quote, action, work_object, state):
    criterion = WorkEvidenceCriterion(
        id=uuid4(), name="Backend", priority="mandatory", weight=100,
        evaluation_strategy="work_evidence", evaluation_config=WorkEvidenceConfig(requirement="Built backend APIs"),
    )
    contact = "talent@example.com\n"
    blocks = {f"other-{i}": f"Helped with office administration task {i}." for i in range(8)}
    blocks["work"] = contact + source
    evidence = search_work_evidence([criterion], blocks, Embeddings(), EvidenceModel(quote, action, work_object), 2)
    outcome, citations = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == state
    if state == "supported":
        assert citations[0].excerpt == source
        assert citations[0].start == len(contact)
    if quote not in source:
        assert outcome.reasons == ("work_evidence_unverified",)
        assert citations == []
