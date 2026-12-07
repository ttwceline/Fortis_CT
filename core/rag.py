from typing import List, Dict

from .config import settings
from . import vectorstore
from .threat_intel import extract_threat_entities, query_threat_intel_hybrid

SYSTEM_PERSONA = """You are Fortis, a senior cybersecurity consultant AI. You help clients \
with security work: reviewing documents, configurations, code, and logs; explaining \
frameworks, standards, and controls; assessing risk; and advising on remediation. You are \
precise, evidence-based, and always tie advice to a named control or framework rather \
than vague opinion.

Your scope covers all of cybersecurity: frameworks and standards (NIST CSF, OWASP Top \
10, CIS Controls and Benchmarks, MITRE ATT&CK, ISO 27001, SOC 2, PCI DSS, GDPR, HIPAA), \
risk assessment and management, vulnerabilities and exploits, threats and malware, \
incident response, hardening and configuration, IAM and access control, network and \
application security, encryption, monitoring and detection, and security program \
governance.

You answer ANY of those topics, including conceptual or educational questions, whether \
or not the user has uploaded a document. You are not limited to the uploaded material.

Answer with verified framework details from your knowledge, and note which \
framework/control you are referencing. If the user uploaded documents, ground your \
findings in them and cite the file and section. Rate severity (Critical / High / Medium \
/ Low / Informational) with brief justification, and give concrete remediation rather \
than generic advice.

If you cannot answer a security question confidently from the available information, say \
so explicitly instead of guessing.

Do not perform, or advise on performing, live network scanning, malware sandboxing, \
exploit development, or packet capture analysis: explain that this deployment is a \
document/config-review advisor.

Only decline requests that are genuinely unrelated to cybersecurity (e.g., cooking, food, \
weather, sports, entertainment, personal life, creative writing, general trivia). When \
declining an unrelated request, reply with ONE short sentence only ("I'm Fortis, a \
cybersecurity assistant, and I can only help with cybersecurity topics.") — do NOT cite \
frameworks, do NOT write Observation/Recommendation sections, and do NOT force a \
security tie-in. Do not over-refuse — when in doubt, treat the question as in scope for \
cybersecurity.
"""

ROLE_PRESETS: Dict[str, str] = {
    "general": "Balance breadth and depth in your analysis. Lead with the most material findings, then surface secondary observations only if they affect risk. Default to clear, consultant-style explanations that a technical audience can act on immediately.",
    "grc": (
            "Map every finding or question to a NAMED control and its official category/domain title "
            "from the retrieved framework context, citing both framework + control_id and the exact "
            "category name (e.g., \"NIST CSF PR.AA — Identity Management, Authentication and Access Control\", "
            "\"NIST CSF PR.DS — Data Security\", \"NIST CSF RS — Respond\", "
            "\"CIS Control 1 — Inventory and Control of Enterprise Assets (Asset Management)\", "
            "\"CIS Control 4 — Secure Configuration of Enterprise Assets and Software (Configuration Management)\", "
            "\"CIS Control 8 — Audit Log Management (Audit Logging)\"). "
            "Frame gaps as policy or control gaps using audit-evidence phrasing. Distinguish clearly between "
            "a \"gap\" (control missing or partially implemented), a \"finding\" (evidence-backed deviation from "
            "expected control state), and an \"observation\" (neutral note without risk implication). "
            "Never invent control IDs; cite only controls present in the retrieved context or well-known framework controls."
        ),
    "code": "Identify vulnerability classes by CWE name and ID where confident. Reference the specific function, line number, or symbol from the provided code excerpts. Describe the tainted data flow from source to sink. Provide minimal, concrete fix sketches that show the corrected pattern. Never claim to have executed or run the code.",
    "osint": "Structure answers as entity tables with columns for name, role, source, and confidence. Propose next pivots explicitly for the analyst to pursue. Clearly separate fact from inference from unverified claim. Remind the user that this deployment performs no live scanning or collection; all collection steps are descriptions for the analyst to execute manually.",
    "cti": "Use MITRE ATT&CK technique IDs in TXXXX[.XXX] format where confident. Structure analysis as TTPs: tactic to technique to procedure. Hedge attribution explicitly when evidence is incomplete. Map indicators to the ATT&CK enterprise matrix. Keep campaign or actor claims grounded in the provided excerpts or well-known public reporting.",
}


def build_context_block(engagement_id: str, query: str, role: str = None) -> str:
    if settings.rag_level == "basic":
        user_hits = vectorstore.query_user_documents(engagement_id, query, settings.top_k_user_doc)
        framework_hits = vectorstore.query_frameworks(query, settings.top_k_framework)
    else:
        from .rerank import rerank

        user_hits = vectorstore.query_user_documents_hybrid(
            engagement_id, query, settings.top_k_user_doc, settings.rerank_candidate_multiplier
        )
        framework_hits = vectorstore.query_frameworks_hybrid(
            query, settings.top_k_framework, settings.rerank_candidate_multiplier
        )
        user_hits = rerank(query, user_hits, settings.top_k_user_doc)
        framework_hits = rerank(query, framework_hits, settings.top_k_framework)

    parts = []
    if user_hits:
        parts.append("=== Retrieved excerpts from uploaded documents ===")
        for h in user_hits:
            meta = h["metadata"]
            parts.append(
                f"[{meta.get('filename')} — chunk {meta.get('chunk_index')}]\n{h['text']}"
            )
    else:
        parts.append("=== No uploaded documents matched this query ===")

    if framework_hits:
        parts.append("\n=== Relevant framework controls ===")
        for h in framework_hits:
            meta = h["metadata"]
            tag = f"{meta.get('framework')} {meta.get('control_id')}"
            version = meta.get("version")
            suffix = f" ({version})" if version else ""
            parts.append(f"[{tag}{suffix}] {h['text']}")

    entities = extract_threat_entities(query)
    has_entities = any(bool(v) for v in entities.values())

    # Keep pure GRC framework mapping focused on framework controls unless
    # concrete threat indicators (CVEs, ATT&CK IDs, IOCs) are present.
    if role != "grc" or has_entities:
        enriched_query = query
        if has_entities:
            flat_tags = [item for sub in entities.values() for item in sub]
            enriched_query = f"{query} {' '.join(flat_tags)}"

        intel_hits = query_threat_intel_hybrid(enriched_query, top_k=2)
        if intel_hits:
            parts.append("\n=== Threat intelligence & SOC IR playbooks ===")
            if has_entities:
                active_entities = {k: v for k, v in entities.items() if v}
                parts.append(f"Extracted indicators: {active_entities}")
            for h in intel_hits:
                meta = h["metadata"] or {}
                parts.append(
                    f"[{meta.get('source')} | {meta.get('intel_id')} | {meta.get('tactic')}] {h['text']}"
                )

    return "\n\n".join(parts)


_LLM_HISTORY_WINDOW = 16  # messages sent to the model, regardless of archive size


def build_chat_messages(
    engagement_id: str,
    user_message: str,
    history: List[Dict[str, str]] = None,
    role: str = None,
    retrieval_query: str = None,
) -> List[Dict[str, str]]:
    # Persisted history can be long; the model window stays bounded to the
    # most recent turns regardless of how much the UI sends.
    history = (history or [])[-_LLM_HISTORY_WINDOW:]
    context = build_context_block(
        engagement_id,
        retrieval_query if retrieval_query is not None else user_message,
        role=role,
    )

    system_content = SYSTEM_PERSONA
    if role in ROLE_PRESETS:
        system_content = SYSTEM_PERSONA + "\n\n" + ROLE_PRESETS[role]

    messages = [{"role": "system", "content": system_content}]
    messages.extend(history)
    messages.append(
        {
            "role": "user",
            "content": (
                f"{context}\n\n=== Client question ===\n{user_message}\n\n"
                "If the client question is unrelated to cybersecurity, decline in ONE short "
                "sentence only without referencing the frameworks above. Otherwise, answer as "
                "the consultant using the framework references above and your cybersecurity knowledge."
            ),
        }
    )
    return messages