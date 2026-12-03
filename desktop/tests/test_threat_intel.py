"""
Unit & integration tests for Stage 3 Threat Intelligence & Guardrail enhancements.
"""
import os
import pytest

os.environ.setdefault("EMBEDDING_BACKEND", "hash-stub")
os.environ.setdefault("FORTIS_LLM_BACKEND", "stub")

from core.threat_intel import extract_threat_entities, has_threat_entities, seed_threat_intel, query_threat_intel_hybrid
from server.orchestration import is_cybersecurity_related
from core import rag, store


def test_extract_threat_entities():
    sample = "Investigate CVE-2024-3094 and T1059.001 traffic to 185.220.101.4 (CWE-787)"
    entities = extract_threat_entities(sample)
    assert "CVE-2024-3094" in entities["cves"]
    assert "T1059.001" in entities["attck_ids"]
    assert "185.220.101.4" in entities["ipv4s"]
    assert "CWE-787" in entities["cwes"]
    assert has_threat_entities(sample) is True


def test_guardrail_approves_cti_indicators_and_rejects_offtopic():
    # Previously falsely refused by baseline regex guardrail
    assert is_cybersecurity_related("Analyze CVE-2024-3094 in xz-utils") is True
    assert is_cybersecurity_related("Triage indicator 185.220.101.4") is True
    assert is_cybersecurity_related("Assess Execution tactic in PowerShell") is True
    # True-negative out-of-scope prompts remain blocked
    assert is_cybersecurity_related("What is the best recipe for sourdough bread?") is False
    assert is_cybersecurity_related("Give me a weekend travel itinerary for Penang.") is False


def test_threat_intel_seeding_and_hybrid_retrieval():
    count = seed_threat_intel(force=True)
    assert count >= 8
    hits = query_threat_intel_hybrid("CVE-2024-3094 xz-utils backdoor", top_k=2)
    assert len(hits) > 0
    assert any(h["metadata"]["intel_id"] == "CVE-2024-3094" for h in hits)


def test_rag_context_injects_threat_intel_block():
    store.init_db()
    seed_threat_intel()
    eng = store.create_engagement("TestClient", "Stage3UnitVerify")
    try:
        ctx = rag.build_context_block(eng["id"], "Analyze CVE-2024-21762 FortiOS impact")
        assert "=== Threat intelligence & SOC IR playbooks ===" in ctx
        assert "CVE-2024-21762" in ctx
    finally:
        store.delete_engagement(eng["id"])