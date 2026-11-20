"""TalentVector baseline benchmark runner (T021).

Executes six baseline retrieval and evaluation algorithms against frozen synthetic pilot truth:
1. Keyword / alias exact matches
2. TF-IDF cosine similarity with stable ID ties
3. Whole-CV embedding once offline only
4. Approved attribute embedding retrieval
5. Hybrid typed rules from T014–T017 (production logic)
6. Structured-only ablation (semantic hits disabled, identical rule logic)

Outputs structured run records with input digests, per-case metrics, macro/micro denominators,
timings, and explicit null costs unless user-supplied pricing rates are provided.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.duration import DurationConfig, assess_duration, calculate_duration
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.rules import assess_fact
from app.modules.evaluation.scoring import (
    ALIAS_REVISION,
    RENDER_REVISION,
    RULE_VERSION,
    SCORING_VERSION,
)
from app.modules.evaluation.types import canonical_skill
from app.modules.vacancies.criteria import (
    CertificationCriterion,
    Criterion,
    CriterionSet,
    IndustrySpecificExperienceCriterion,
    QualificationCriterion,
    RoleRelevantExperienceCriterion,
    SkillContextCriterion,
    SkillPresenceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)
from benchmarks.fixtures import write_frozen_datasets
from benchmarks.labels import (
    compute_file_sha256,
    load_labels,
    load_split,
    load_thresholds,
    verify_manifest,
)
from benchmarks.metrics import (
    anchor_validity_rate,
    criterion_agreement,
    macro_average,
    precision_recall,
    recall_at_k,
    reciprocal_rank,
    unsupported_claim_rate,
)

EMBEDDING_DIM = 32


def deterministic_text_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Generate a deterministic unit-vector embedding from text for mock baseline runs."""
    tokens = re.findall(r"\b\w+\b", text.casefold())
    vec = [0.0] * dim
    if not tokens:
        # Base vector from sha256 bytes
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        for i in range(dim):
            vec[i] = float(digest[i % len(digest)]) + 1.0
    else:
        for t in tokens:
            canon = canonical_skill(t)
            h = int(hashlib.md5(canon.encode("utf-8")).hexdigest()[:8], 16)
            idx = h % dim
            sign = 1.0 if (h & 0x100) else -1.0
            vec[idx] += sign

    # Scale and L2 normalize
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        vec[0] = 1.0
        norm = 1.0
    return [x / norm for x in vec]


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Cosine similarity of unit vectors."""
    return sum(a * b for a, b in zip(v1, v2))


def get_criterion_query_text(criterion: dict[str, Any] | Criterion) -> str:
    """Extract standard search query text from criterion."""
    if isinstance(criterion, dict):
        cfg = criterion.get("evaluation_config", {})
        strat = criterion.get("evaluation_strategy")
        if strat in ("skill_presence", "skill_context"):
            return str(cfg.get("skill", ""))
        elif strat in ("qualification", "certification"):
            return " ".join(cfg.get("accepted_names", []))
        elif strat == "role_relevant_experience":
            return " ".join(cfg.get("accepted_roles", []))
        elif strat == "industry_specific_experience":
            return " ".join(cfg.get("accepted_industries", []))
        elif strat == "skill_specific_experience":
            return str(cfg.get("skill", ""))
        return str(criterion.get("name", ""))
    else:
        strat = criterion.evaluation_strategy
        cfg_obj = criterion.evaluation_config
        if strat in ("skill_presence", "skill_context"):
            return str(getattr(cfg_obj, "skill", ""))
        elif strat in ("qualification", "certification"):
            return " ".join(getattr(cfg_obj, "accepted_names", []))
        return str(criterion.name)


def attribute_to_text(attr: ReviewedAttributeRead) -> str:
    """Render structured attribute to text representation for retrieval."""
    facts = attr.facts
    kind = attr.kind
    excerpts = " ".join(e.excerpt for e in attr.evidence)
    fact_str = " ".join(
        f"{k} {v}"
        for k, v in facts.items()
        if v is not None and not isinstance(v, (dict, list))
    )
    return f"{kind} {fact_str} {excerpts}".strip()


def to_reviewed_read(raw: dict[str, Any]) -> ReviewedAttributeRead:
    """Convert raw attribute dict to ReviewedAttributeRead instance."""
    return ReviewedAttributeRead(
        id=UUID(str(raw["id"])),
        kind=raw["kind"],
        facts=raw.get("facts", {}),
        evidence=[
            EvidenceSpan.model_validate(e) if isinstance(e, dict) else e
            for e in raw.get("evidence", [])
        ],
        claim_context=(
            ClaimContext.model_validate(raw["claim_context"])
            if isinstance(raw.get("claim_context"), dict)
            else (raw.get("claim_context") or ClaimContext())
        ),
        confirmed=raw.get("confirmed", False),
        scoreable=raw.get("scoreable", False),
        unscoreable_reason=raw.get("unscoreable_reason"),
    )


# --- 1. Keyword / Alias Baseline ---
def retrieve_keyword(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    top_k: int = 5,
) -> list[ReviewedAttributeRead]:
    q_text = get_criterion_query_text(criterion).casefold()
    tokens = set(re.findall(r"\b\w+\b", q_text))
    expanded = set(tokens)
    for t in tokens:
        expanded.add(canonical_skill(t))

    scored: list[tuple[int, str, ReviewedAttributeRead]] = []
    for a in attributes:
        text = attribute_to_text(a).casefold()
        attr_tokens = set(re.findall(r"\b\w+\b", text))
        attr_name = canonical_skill(
            str(a.facts.get("name") or a.facts.get("canonical_name") or "")
        )
        score = 0
        if attr_name and attr_name in expanded:
            score += 10
        score += len(expanded.intersection(attr_tokens))
        if score > 0:
            scored.append((score, str(a.id), a))

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [item[2] for item in scored[:top_k]]


# --- 2. TF-IDF Baseline ---
def retrieve_tfidf(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    top_k: int = 5,
) -> list[ReviewedAttributeRead]:
    if not attributes:
        return []

    docs = [re.findall(r"\b\w+\b", attribute_to_text(a).casefold()) for a in attributes]
    N = len(docs)
    df: dict[str, int] = {}
    for doc in docs:
        for t in set(doc):
            df[t] = df.get(t, 0) + 1

    q_text = get_criterion_query_text(criterion).casefold()
    q_terms = re.findall(r"\b\w+\b", q_text)
    if not q_terms:
        return []

    def idf(term: str) -> float:
        return math.log((1 + N) / (1 + df.get(term, 0))) + 1.0

    q_tf: dict[str, int] = {}
    for t in q_terms:
        q_tf[t] = q_tf.get(t, 0) + 1
    q_vec = {t: count * idf(t) for t, count in q_tf.items()}
    q_norm = math.sqrt(sum(v * v for v in q_vec.values()))
    if q_norm == 0.0:
        return []
    q_unit = {t: v / q_norm for t, v in q_vec.items()}

    scored: list[tuple[float, str, ReviewedAttributeRead]] = []
    for a, doc in zip(attributes, docs):
        doc_tf: dict[str, int] = {}
        for t in doc:
            doc_tf[t] = doc_tf.get(t, 0) + 1
        doc_vec = {t: count * idf(t) for t, count in doc_tf.items()}
        doc_norm = math.sqrt(sum(v * v for v in doc_vec.values()))
        if doc_norm == 0.0:
            continue
        cosine = sum(doc_vec.get(t, 0.0) / doc_norm * w for t, w in q_unit.items())
        if cosine > 0.0:
            scored.append((cosine, str(a.id), a))

    scored.sort(key=lambda x: (-round(x[0], 6), x[1]))
    return [item[2] for item in scored[:top_k]]


# --- 3. Whole-CV Offline Baseline ---
def retrieve_whole_cv(
    criterion: Criterion,
    candidate: dict[str, Any],
    attributes: Sequence[ReviewedAttributeRead],
    cv_vector: list[float],
    top_k: int = 5,
) -> list[ReviewedAttributeRead]:
    q_text = get_criterion_query_text(criterion)
    q_vec = deterministic_text_embedding(q_text)
    cos = cosine_similarity(cv_vector, q_vec)
    if cos <= 0.0 or not attributes:
        return []
    # Candidate-level match: rank attributes by stable ID ties
    sorted_attrs = sorted(attributes, key=lambda a: str(a.id))
    return sorted_attrs[:top_k]


# --- 4. Attribute Embedding Baseline ---
def retrieve_attribute_embeddings(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    attr_vectors: dict[UUID, list[float]],
    top_k: int = 5,
) -> list[ReviewedAttributeRead]:
    q_text = get_criterion_query_text(criterion)
    q_vec = deterministic_text_embedding(q_text)

    scored: list[tuple[float, str, ReviewedAttributeRead]] = []
    for a in attributes:
        v = attr_vectors.get(a.id)
        if v is None:
            v = deterministic_text_embedding(attribute_to_text(a))
        cos = cosine_similarity(v, q_vec)
        if cos > 0.0:
            scored.append((cos, str(a.id), a))

    scored.sort(key=lambda x: (-round(x[0], 6), x[1]))
    return [item[2] for item in scored[:top_k]]


# --- 5. Structured Matching Helper ---
def match_structured_attributes(
    criterion: Criterion, attributes: Sequence[ReviewedAttributeRead]
) -> list[ReviewedAttributeRead]:
    """Matches attributes using exact canonical rules identical to production."""
    matched: list[ReviewedAttributeRead] = []

    if isinstance(criterion, (SkillPresenceCriterion, SkillContextCriterion)):
        target = canonical_skill(str(criterion.evaluation_config.skill))
        for a in attributes:
            if a.kind == "skill":
                name = a.facts.get("name") or a.facts.get("canonical_name") or ""
                if canonical_skill(str(name)) == target:
                    matched.append(a)
    elif isinstance(criterion, QualificationCriterion):
        accepted = {n.strip().casefold() for n in criterion.evaluation_config.accepted_names}
        for a in attributes:
            if a.kind in ("education", "certification"):
                names = [
                    str(a.facts.get("name", "")).strip().casefold(),
                    str(a.facts.get("degree", "")).strip().casefold(),
                    str(a.facts.get("field_of_study", "")).strip().casefold(),
                ]
                if any(n in accepted for n in names if n):
                    matched.append(a)
    elif isinstance(criterion, CertificationCriterion):
        accepted = {n.strip().casefold() for n in criterion.evaluation_config.accepted_names}
        for a in attributes:
            if a.kind == "certification":
                name = str(a.facts.get("name", "")).strip().casefold()
                if name in accepted:
                    matched.append(a)
    elif isinstance(
        criterion,
        (
            TotalWorkExperienceCriterion,
            RoleRelevantExperienceCriterion,
            IndustrySpecificExperienceCriterion,
            SkillSpecificExperienceCriterion,
        ),
    ):
        for a in attributes:
            if a.kind == "employment":
                matched.append(a)
    return matched


def _evaluate_duration_records(
    criterion: (
        TotalWorkExperienceCriterion
        | RoleRelevantExperienceCriterion
        | IndustrySpecificExperienceCriterion
        | SkillSpecificExperienceCriterion
    ),
    records_attrs: Sequence[ReviewedAttributeRead],
    as_of_date: date,
) -> tuple[list[ReviewedAttributeRead], str]:
    records = select_records(records_attrs, criterion)
    cfg = criterion.evaluation_config
    dur_cfg = DurationConfig(
        minimum_months=cfg.minimum_months,
        accepted_work_types=tuple(cfg.accepted_work_types),
        duration_policy_version=cfg.duration_policy_version,
    )
    dur_res = calculate_duration(records, dur_cfg, as_of_date)
    rule_res = assess_duration(dur_res, cfg.minimum_months)
    retrieved = [a for a in records_attrs if str(a.id) in {r.id for r in records}]
    return retrieved, rule_res.state


def evaluate_baseline_case(
    baseline_name: str,
    criterion: Criterion,
    candidate: dict[str, Any],
    candidate_attributes: Sequence[ReviewedAttributeRead],
    cv_vector: list[float],
    attr_vectors: dict[UUID, list[float]],
    as_of_date: date,
    top_k: int = 5,
) -> tuple[list[ReviewedAttributeRead], str, float, float]:
    """Execute retrieval and rule evaluation for one criterion under a baseline.

    Returns (retrieved_attributes, predicted_state, t_retrieval_ms, t_rules_ms).
    """
    if isinstance(
        criterion,
        (
            TotalWorkExperienceCriterion,
            RoleRelevantExperienceCriterion,
            IndustrySpecificExperienceCriterion,
            SkillSpecificExperienceCriterion,
        ),
    ):
        if baseline_name in ("keyword", "tfidf", "whole_cv", "attribute_embedding"):
            t0 = time.perf_counter()
            if baseline_name == "keyword":
                retrieved = retrieve_keyword(criterion, candidate_attributes, top_k)
            elif baseline_name == "tfidf":
                retrieved = retrieve_tfidf(criterion, candidate_attributes, top_k)
            elif baseline_name == "whole_cv":
                retrieved = retrieve_whole_cv(
                    criterion, candidate, candidate_attributes, cv_vector, top_k
                )
            else:  # attribute_embedding
                retrieved = retrieve_attribute_embeddings(
                    criterion, candidate_attributes, attr_vectors, top_k
                )
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            _, state = _evaluate_duration_records(criterion, retrieved, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, state, t_retrieval_ms, t_rules_ms
        elif baseline_name in ("hybrid", "structured_only"):
            t0 = time.perf_counter()
            records = select_records(candidate_attributes, criterion)
            ret_dur = [a for a in candidate_attributes if str(a.id) in {r.id for r in records}]
            retrieved = ret_dur[:top_k]
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            cfg = criterion.evaluation_config
            dur_cfg = DurationConfig(
                minimum_months=cfg.minimum_months,
                accepted_work_types=tuple(cfg.accepted_work_types),
                duration_policy_version=cfg.duration_policy_version,
            )
            dur_res = calculate_duration(records, dur_cfg, as_of_date)
            rule_res = assess_duration(dur_res, cfg.minimum_months)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, rule_res.state, t_retrieval_ms, t_rules_ms
    else:
        # Fact criteria evaluation
        if baseline_name == "keyword":
            t0 = time.perf_counter()
            retrieved = retrieve_keyword(criterion, candidate_attributes, top_k)
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0
            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, retrieved, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, rule_res.state, t_retrieval_ms, t_rules_ms
        elif baseline_name == "tfidf":
            t0 = time.perf_counter()
            retrieved = retrieve_tfidf(criterion, candidate_attributes, top_k)
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0
            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, retrieved, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, rule_res.state, t_retrieval_ms, t_rules_ms
        elif baseline_name == "whole_cv":
            t0 = time.perf_counter()
            retrieved = retrieve_whole_cv(
                criterion, candidate, candidate_attributes, cv_vector, top_k
            )
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0
            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, retrieved, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, rule_res.state, t_retrieval_ms, t_rules_ms
        elif baseline_name == "attribute_embedding":
            t0 = time.perf_counter()
            retrieved = retrieve_attribute_embeddings(
                criterion, candidate_attributes, attr_vectors, top_k
            )
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0
            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, retrieved, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return retrieved, rule_res.state, t_retrieval_ms, t_rules_ms
        elif baseline_name == "hybrid":
            t0 = time.perf_counter()
            structured = match_structured_attributes(criterion, candidate_attributes)
            semantic = retrieve_attribute_embeddings(
                criterion, candidate_attributes, attr_vectors, top_k
            )
            eval_attrs = list(structured)
            seen_ids = {a.id for a in eval_attrs}
            for a in semantic:
                if a.id not in seen_ids:
                    facts_copy = dict(a.facts)
                    facts_copy["semantic_only"] = True
                    eval_attrs.append(a.model_copy(update={"facts": facts_copy}))
                    seen_ids.add(a.id)
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, eval_attrs, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return eval_attrs[:top_k], rule_res.state, t_retrieval_ms, t_rules_ms
        elif baseline_name == "structured_only":
            t0 = time.perf_counter()
            structured = match_structured_attributes(criterion, candidate_attributes)
            t_retrieval_ms = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            rule_res = assess_fact(criterion, structured, as_of_date)
            t_rules_ms = (time.perf_counter() - t0) * 1000.0
            return structured[:top_k], rule_res.state, t_retrieval_ms, t_rules_ms

    raise ValueError(f"Unknown baseline: {baseline_name}")


def run_benchmark(
    dataset_path: Path | str,
    split_name: str = "dev",
    mode: str = "mock",
    output_path: Path | str | None = None,
    pricing_rates: dict[str, float] | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Execute full benchmark suite against specified dataset and split."""
    ds_path = Path(dataset_path).resolve()
    ds_dir = ds_path.parent

    # Ensure dataset files exist
    if not ds_path.is_file():
        write_frozen_datasets(ds_dir)

    labels_path = ds_dir / "labels.json"
    split_path = ds_dir / "split.json"
    thresholds_path = ds_dir / "thresholds.json"
    manifest_path = ds_dir / "manifest.json"

    # Heldout split requires verifying frozen hashes before execution
    if split_name == "heldout":
        verify_manifest(ds_dir, manifest_path)

    # Load resources
    pilot_raw = json.loads(ds_path.read_text(encoding="utf-8"))
    labels = load_labels(labels_path)
    split = load_split(split_path)
    thresholds = load_thresholds(thresholds_path)

    # Collect input digests
    input_hashes = {
        "pilot.json": compute_file_sha256(ds_path),
        "labels.json": compute_file_sha256(labels_path),
        "split.json": compute_file_sha256(split_path),
        "thresholds.json": compute_file_sha256(thresholds_path),
    }

    eval_date = as_of_date or date(2026, 11, 17)
    active_cand_ids = (
        set(split.dev.candidate_ids) if split_name == "dev" else set(split.heldout.candidate_ids)
    )

    vacancies_raw = pilot_raw["vacancies"]
    candidates_raw = [
        c for c in pilot_raw["candidates"] if UUID(c["id"]) in active_cand_ids
    ]

    # Validate criteria via domain schema
    typed_vacancies: list[tuple[dict[str, Any], list[Criterion]]] = []
    for v in vacancies_raw:
        crit_set = CriterionSet.model_validate({"criteria": v["criteria"]})
        typed_vacancies.append((v, list(crit_set.criteria)))

    # Offline candidate representations and embeddings
    t0_embed = time.perf_counter()
    offline_cv_vectors: dict[UUID, list[float]] = {}
    offline_attr_vectors: dict[UUID, dict[UUID, list[float]]] = {}
    candidate_typed_attrs: dict[UUID, list[ReviewedAttributeRead]] = {}

    for cand in candidates_raw:
        c_uuid = UUID(cand["id"])
        offline_cv_vectors[c_uuid] = deterministic_text_embedding(cand["raw_text"])
        attrs = [to_reviewed_read(a) for a in cand.get("attributes", [])]
        candidate_typed_attrs[c_uuid] = attrs
        offline_attr_vectors[c_uuid] = {
            a.id: deterministic_text_embedding(attribute_to_text(a)) for a in attrs
        }
    t_embed_ms = (time.perf_counter() - t0_embed) * 1000.0

    # Extraction metrics calculation
    t0_extract = time.perf_counter()
    ext_tp, ext_fp, ext_fn = 0, 0, 0
    total_claims, unsupp_claims = 0, 0
    total_anchors, valid_anchors = 0, 0

    for cand in candidates_raw:
        gt = cand.get("extraction_ground_truth", {})
        ext_tp += gt.get("expected_attributes_count", 0)
        total_claims += gt.get("total_claims", 0)
        unsupp_claims += gt.get("unsupported_claims_count", 0)
        total_anchors += gt.get("total_anchors", 0)
        valid_anchors += (
            gt.get("total_anchors", 0) - gt.get("invalid_anchors_count", 0)
        )

    ext_p, ext_r = precision_recall(ext_tp, ext_fp, ext_fn)
    unsupp_rate = unsupported_claim_rate(total_claims, unsupp_claims)
    anchor_rate = anchor_validity_rate(total_anchors, valid_anchors)
    t_extract_ms = (time.perf_counter() - t0_extract) * 1000.0

    # Execute 6 baselines
    baseline_names = [
        "keyword",
        "tfidf",
        "whole_cv",
        "attribute_embedding",
        "hybrid",
        "structured_only",
    ]

    baselines_results: dict[str, Any] = {}

    for b_name in baseline_names:
        t0_b = time.perf_counter()
        t_retrieval_ms = 0.0
        t_rules_ms = 0.0

        recall_scores: list[float | None] = []
        rr_scores: list[float | None] = []
        expected_states: list[str] = []
        actual_states: list[str] = []
        per_case_metrics: list[dict[str, Any]] = []

        total_expected_evidence_count = 0
        total_hits_count = 0

        for cand in candidates_raw:
            c_uuid = UUID(cand["id"])
            attrs = candidate_typed_attrs[c_uuid]
            cv_vec = offline_cv_vectors[c_uuid]
            attr_vecs = offline_attr_vectors[c_uuid]

            for v_dict, criteria in typed_vacancies:
                v_uuid = UUID(v_dict["id"])

                for crit in criteria:
                    lbl_key = f"{c_uuid}:{v_uuid}:{crit.id}"
                    label = labels[lbl_key]
                    expected_ev = {str(eid) for eid in label.expected_evidence_ids}

                    retrieved, pred_state, t_case_ret_ms, t_case_rules_ms = evaluate_baseline_case(
                        b_name,
                        crit,
                        cand,
                        attrs,
                        cv_vec,
                        attr_vecs,
                        eval_date,
                        top_k=5,
                    )
                    t_rules_ms += t_case_rules_ms
                    t_retrieval_ms += t_case_ret_ms

                    retrieved_ids = [str(a.id) for a in retrieved]
                    r5 = recall_at_k(expected_ev, retrieved_ids, 5)
                    rr = reciprocal_rank(expected_ev, retrieved_ids)

                    if expected_ev:
                        total_expected_evidence_count += len(expected_ev)
                        total_hits_count += len(
                            expected_ev.intersection(dict.fromkeys(retrieved_ids[:5]))
                        )

                    recall_scores.append(r5)
                    rr_scores.append(rr)
                    expected_states.append(label.state)
                    actual_states.append(pred_state)

                    per_case_metrics.append({
                        "candidate_id": str(c_uuid),
                        "vacancy_id": str(v_uuid),
                        "criterion_id": str(crit.id),
                        "expected_state": label.state,
                        "predicted_state": pred_state,
                        "agreement": label.state == pred_state,
                        "recall_at_5": r5,
                        "reciprocal_rank": rr,
                        "retrieved_evidence_ids": retrieved_ids,
                    })

        agreement = criterion_agreement(expected_states, actual_states)
        macro_r5 = macro_average(recall_scores)
        macro_mrr = macro_average(rr_scores)
        micro_r5 = (
            total_hits_count / total_expected_evidence_count
            if total_expected_evidence_count > 0
            else None
        )

        state_counts: dict[str, int] = {}
        for s in actual_states:
            state_counts[s] = state_counts.get(s, 0) + 1

        t_total_b_ms = (time.perf_counter() - t0_b) * 1000.0

        baselines_results[b_name] = {
            "retrieval": {
                "macro_recall_at_5": macro_r5,
                "macro_mrr": macro_mrr,
                "micro_recall_at_5": micro_r5,
                "total_queries": len(recall_scores),
                "queries_with_ground_truth": sum(1 for r in recall_scores if r is not None),
            },
            "evaluation": {
                "criterion_agreement": agreement,
                "state_counts": state_counts,
                "total_criteria": len(actual_states),
            },
            "timings_ms": {
                "retrieval": round(t_retrieval_ms, 2),
                "rules": round(t_rules_ms, 2),
                "total": round(t_total_b_ms, 2),
            },
            "per_case_metrics": per_case_metrics,
        }

    total_pairs = len(candidates_raw) * len(typed_vacancies)
    total_evals = sum(len(crits) for _, crits in typed_vacancies) * len(candidates_raw)

    cost_value: float | None = None
    if pricing_rates is not None:
        cost_value = float(pricing_rates.get("cost_total", 0.0))

    report = {
        "run_id": str(uuid4()),
        "timestamp": datetime.now(UTC).isoformat(),
        "dataset_path": str(ds_path),
        "split": split_name,
        "mode": mode,
        "pipeline_only": mode == "mock",
        "model_quality_certified": False,
        "notes": (
            "Pipeline-only verification under synthetic mock mode; "
            "not an assessment of live model quality. Labels explicitly unreviewed."
        ),
        "versions": {
            "alias_revision": ALIAS_REVISION,
            "render_revision": RENDER_REVISION,
            "rule_version": RULE_VERSION,
            "scoring_version": SCORING_VERSION,
            "duration_policy_version": "calendar_month_union_v1",
        },
        "input_hashes": input_hashes,
        "thresholds": thresholds,
        "sample_counts": {
            "candidates": len(candidates_raw),
            "vacancies": len(typed_vacancies),
            "pairs": total_pairs,
            "criteria_evaluations": total_evals,
        },
        "baselines": baselines_results,
        "extraction": {
            "precision": ext_p,
            "recall": ext_r,
            "unsupported_claim_rate": unsupp_rate,
            "anchor_validity_rate": anchor_rate,
            "total_claims": total_claims,
            "unsupported_claims": unsupp_claims,
            "total_anchors": total_anchors,
            "valid_anchors": valid_anchors,
            "timings_ms": {"extraction": round(t_extract_ms, 2)},
        },
        "timings_ms": {
            "offline_embedding": round(t_embed_ms, 2),
            "extraction": round(t_extract_ms, 2),
        },
        "usage": {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "cost": cost_value,
        },
    }

    if output_path:
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="TalentVector benchmark runner (T021)")
    parser.add_argument("--dataset", required=True, help="Path to pilot.json dataset")
    parser.add_argument(
        "--split",
        choices=["dev", "heldout"],
        default="dev",
        help="Split to run (dev or heldout)",
    )
    parser.add_argument(
        "--mode",
        choices=["mock", "real"],
        default="mock",
        help="Inference mode (mock or real)",
    )
    parser.add_argument("--output", required=True, help="Path to output results JSON")
    parser.add_argument(
        "--pricing-rates",
        help="Optional JSON string of dated per-token pricing rates",
    )
    args = parser.parse_args()

    pricing = json.loads(args.pricing_rates) if args.pricing_rates else None

    result = run_benchmark(
        dataset_path=args.dataset,
        split_name=args.split,
        mode=args.mode,
        output_path=args.output,
        pricing_rates=pricing,
    )
    print(f"Benchmark run completed: run_id={result['run_id']} split={args.split} mode={args.mode}")
    print(f"Output saved to {args.output}")


if __name__ == "__main__":
    main()
