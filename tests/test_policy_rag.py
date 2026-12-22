from __future__ import annotations

from fintrust.config import get_settings
from fintrust.rag.policy_index import HashingEmbedder, get_policy_index, load_chunks


def test_chunks_carry_document_version_section_ids():
    chunks = load_chunks(get_settings().policies_dir)
    assert len(chunks) >= 15
    c = next(c for c in chunks if c.document_id == "POL-CARD-UNAUTH")
    assert c.version == "3.2" and c.chunk_id.startswith("POL-CARD-UNAUTH#c") and c.section


def test_embeddings_are_normalised_and_deterministic():
    e = HashingEmbedder()
    v1, v2 = e.embed("unauthorized card payment"), e.embed("unauthorized card payment")
    assert v1 == v2 and abs(sum(x * x for x in v1) - 1) < 1e-9


def test_retrieves_relevant_unauthorized_card_policy():
    r = get_policy_index().search("unauthorized online card payment unrecognized device location differs", 3, 0.12)
    assert not r.abstained
    assert r.citations[0].document_id == "POL-CARD-UNAUTH"
    assert r.citations[0].section.startswith("3.")


def test_retrieves_duplicate_policy():
    r = get_policy_index().search("charged twice same merchant same amount duplicate", 3, 0.12)
    assert r.citations[0].document_id == "POL-DUPLICATE-PAY"


def test_abstains_when_no_relevant_policy():
    r = get_policy_index().search("cryptocurrency exchange virtual digital asset wallet", 3, 0.12)
    assert r.abstained and r.citations == [] and "threshold" in r.abstention_reason
