# -*- coding: utf-8 -*-
"""Traceability gate: every guarantee in ``claims.json`` must still be present
verbatim in its named doc file *and* pinned by a named test function.

This is the mechanical closure for the review-loop failure mode where "I read
the code again and found nothing new" — the author's blind spots repeat each
round.  The registry ties a documented sentence to an executable test, so
editing the sentence (without updating the registry) or renaming the test
(without updating the registry) fails CI.  Add a claim whenever SKILL.md gains
a hard guarantee.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

_SKILL_DIR = Path(__file__).resolve().parents[1]
_REGISTRY = _SKILL_DIR / "tests" / "claims.json"


def _load_claims() -> list[dict]:
    payload = json.loads(_REGISTRY.read_text(encoding="utf-8"))
    claims = payload["claims"]
    assert isinstance(claims, list) and claims, "claims.json has no claims"
    return claims


def _test_functions(module_path: Path) -> set[str]:
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }


CLAIMS = _load_claims()


def test_registry_claims_are_unique() -> None:
    ids = [c["id"] for c in CLAIMS]
    assert len(ids) == len(set(ids)), f"duplicate claim ids: {ids}"


def test_registry_has_at_least_ten_pinned_guarantees() -> None:
    assert len(CLAIMS) >= 10, (
        f"registry shrank to {len(CLAIMS)} claims; the review loop's closure "
        "depends on every hard guarantee being pinned — do not drop claims"
    )


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda c: c["id"])
def test_claim_anchor_is_present_in_doc(claim: dict) -> None:
    doc_path = _SKILL_DIR / claim["doc"]
    assert doc_path.is_file(), f"claim {claim['id']}: doc {claim['doc']} missing"
    text = doc_path.read_text(encoding="utf-8")
    assert claim["anchor"] in text, (
        f"claim {claim['id']}: anchor not found verbatim in {claim['doc']}.\n"
        f"  expected: {claim['anchor']!r}\n"
        "  If you edited this sentence, update claims.json to match (the "
        "registry is the source of truth for the guarantee's wording)."
    )


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda c: c["id"])
def test_claim_is_pinned_by_a_live_test_function(claim: dict) -> None:
    module_path = _SKILL_DIR / "tests" / claim["test_module"]
    assert module_path.is_file(), (
        f"claim {claim['id']}: test module {claim['test_module']} missing"
    )
    funcs = _test_functions(module_path)
    assert claim["test_function"] in funcs, (
        f"claim {claim['id']}: test function {claim['test_function']!r} not "
        f"defined in {claim['test_module']}. If you renamed or deleted it, "
        "either restore it or re-point the claim in claims.json to its "
        "replacement (the guarantee must remain pinned by an executable test)."
    )
