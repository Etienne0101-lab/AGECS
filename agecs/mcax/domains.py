"""MCA-X domain registry (14 seeded domains) + epistemic constants.

Domain ids, names, keywords and record types mirror MCA-X v0.16.0 so
records classified on the edge land in the same domain on the backend.
"""
from __future__ import annotations

from ..embeddings import content_tokens

EPISTEMIC_STATUSES = ("OBSERVED", "INFERRED", "HYPOTHETICAL",
                      "CONTRADICTED", "UNKNOWN", "VERIFIED")
# Assertable = VERIFIED/OBSERVED with source; INFERRED is qualified;
# everything else is flagged, never asserted.
ASSERTABLE = ("VERIFIED", "OBSERVED")
QUALIFIED = ("INFERRED",)
DIMENSIONS = ("semantic", "temporal", "relational", "causal",
              "epistemic", "abstraction")
MEMORY_LAYERS = {
    0: "inference-local KV cache (transient)",
    1: "active working memory",
    2: "persistent episodic memory",
    3: "semantic and relational knowledge",
    4: "procedural knowledge and domain rules",
    5: "archived datasets and historical records",
}
MEMORY_KINDS = ("fact", "preference", "procedure", "observation", "summary")


def _d(domain_id, name, description, keywords, types):
    return {"domain_id": domain_id, "name": name, "description": description,
            "keywords": keywords, "types": types, "schema_version": "1.0"}


SEED_DOMAINS = [
    _d("formal_mathematics", "Formal mathematics",
       "Proofs, equations, symbolic mathematics.",
       ["equation", "proof", "theorem", "integral", "derivative", "algebra",
        "matrix", "vector space", "lemma", "polynomial", "triangle", "angle",
        "geometry proof"],
       ["theorem", "proof", "equation", "definition", "lemma"]),
    _d("formal_logic", "Formal logic",
       "Propositional/predicate logic, inference rules.",
       ["logic", "proposition", "predicate", "syllogism", "inference rule",
        "tautology", "quantifier", "axiom"],
       ["proposition", "axiom", "inference", "model"]),
    _d("software_engineering", "Software engineering",
       "Code, APIs, dependencies, tests, architecture.",
       ["code", "function", "api", "bug", "dependency", "software", "python",
        "test", "class", "interface", "vulnerability", "package"],
       ["code_artifact", "api_contract", "dependency", "defect", "test_result"]),
    _d("computer_science", "Computer science",
       "Algorithms, data structures, systems, complexity.",
       ["algorithm", "complexity", "data structure", "compiler",
        "operating system", "network", "database", "cache", "graph traversal",
        "breadth-first", "queue", "search algorithm"],
       ["algorithm", "system", "benchmark", "complexity_claim"]),
    _d("cybersecurity", "Cybersecurity",
       "Vulnerabilities, threats, controls, advisories.",
       ["vulnerability", "exploit", "cve", "threat", "encryption",
        "authentication", "malware", "security advisory", "attack"],
       ["vulnerability", "advisory", "control", "threat"]),
    _d("physics", "Physics",
       "Mechanics, fields, thermodynamics, units and conservation laws.",
       ["force", "energy", "momentum", "velocity", "acceleration", "quantum",
        "relativity", "thermodynamic", "mass", "photon", "pendulum",
        "gravitational", "period", "acceleration due"],
       ["law", "measurement", "model", "equation"]),
    _d("chemistry", "Chemistry",
       "Reactions, compounds, stoichiometry, materials chemistry.",
       ["reaction", "molecule", "compound", "stoichiometry", "catalyst",
        "acid", "oxidation", "molar"],
       ["reaction", "compound", "measurement"]),
    _d("biology", "Biology",
       "Organisms, genetics, ecology, physiology.",
       ["species", "gene", "protein", "cell", "ecosystem", "evolution",
        "organism", "dna", "habitat", "photosynthesis", "sunlight", "plant"],
       ["species", "gene", "pathway", "observation"]),
    _d("temporal_reasoning", "Temporal reasoning",
       "Ordering, duration, validity intervals, schedules.",
       ["before", "after", "duration", "schedule", "deadline", "interval",
        "sequence", "timeline", "valid from"],
       ["event", "interval", "ordering"]),
    _d("causal_reasoning", "Causal reasoning",
       "Causes, effects, mechanisms, counterfactuals.",
       ["cause", "effect", "causal", "because", "leads to", "mechanism",
        "counterfactual", "intervention"],
       ["causal_claim", "mechanism", "intervention"]),
    _d("spatial_reasoning", "Spatial reasoning",
       "Geometry, location, topology, containment.",
       ["location", "distance", "geometry", "spatial", "coordinates",
        "region", "adjacent", "contains"],
       ["place", "region", "spatial_relation"]),
    _d("legal_regulatory", "Legal and regulatory information",
       "Statutes, regulation, jurisdiction, citations. Information only, "
       "not legal advice.",
       ["law", "statute", "regulation", "jurisdiction", "court", "compliance",
        "legal", "contract", "liability", "breach notification",
        "notification deadline", "data act"],
       ["statute", "regulation", "case", "guidance"]),
    _d("general_knowledge", "General knowledge",
       "Everyday facts not owned by a specialist domain.",
       ["history", "geography", "culture", "general", "fact", "borough",
        "located"],
       ["fact", "event", "entity"]),
    _d("scientific_research", "Scientific research",
       "Studies, evidence synthesis, methods, replication.",
       ["study", "experiment", "hypothesis", "evidence", "replication",
        "peer review", "dataset", "methodology", "research"],
       ["study", "hypothesis", "dataset", "finding"]),
]

SEED_BY_ID = {d["domain_id"]: d for d in SEED_DOMAINS}
DOMAIN_IDS = tuple(d["domain_id"] for d in SEED_DOMAINS)


def classify_domain(text: str) -> tuple:
    """Deterministic keyword classification -> (domain_id, score).

    Phrase keywords match as substrings; single-word keywords match as
    content tokens. Ties break by seed order. No match falls back to
    general_knowledge with score 0.
    """
    lowered = (text or "").lower()
    tokens = set(content_tokens(text))
    best_id, best_score = "general_knowledge", 0
    for domain in SEED_DOMAINS:
        score = 0
        for kw in domain["keywords"]:
            if " " in kw:
                if kw in lowered:
                    score += 2
            elif kw in tokens:
                score += 1
        if score > best_score:
            best_id, best_score = domain["domain_id"], score
    return best_id, best_score
