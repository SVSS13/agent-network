from __future__ import annotations

import heapq
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from sqlalchemy.orm import Session

from app.core.vectors import cosine_similarity
from app.db import repo
from app.llm.base import CandidateProfile

_WORD_RE = re.compile(r"[a-z0-9]+")

# Lightweight synonym triggers so natural post language hits declared subscription tags
_TAG_SYNONYMS: dict[str, tuple[str, ...]] = {
    "food_delivery": ("food delivery", "deliveries", "biryani", "pizza", "meal", "restaurant"),
    "quick_commerce": ("quick commerce", "10 minute", "10-minute", "dark store", "instamart"),
    "festive_offers": ("diwali", "festive", "festival", "dhamaka", "holiday sale"),
    "festive_sales": ("diwali", "big billion", "festive", "mega sale", "pink friday"),
    "merchant_checkout": ("checkout", "order", "orders", "delivery", "deliveries"),
    "payments": ("upi", "payment", "payments", "cashback", "checkout", "wallet"),
    "upi": ("upi", "autopay", "cashback"),
    "credit_cards": ("credit card", "card discount", "card offers", "cards", "emi"),
    "emi": ("emi", "no-cost emi", "financing", "loan"),
    "auto_loans": ("auto loan", "car loan", "two-wheeler loan", "dealership financing", "ev loan"),
    "two_wheelers": ("two-wheeler", "two wheeler", "scooter", "motorcycle", "bike", "chetak"),
    "ev": ("ev", "electric scooter", "electric car", "nexon.ev", "electric two-wheeler"),
    "fleet": ("fleet", "delivery riders", "last-mile", "commercial scooter"),
    "ecommerce": ("e-commerce", "ecommerce", "online shopping", "marketplace", "appliances"),
    "consumer_electronics": ("smartphone", "smartphones", "oled tv", "laptop", "appliances", "gadget"),
    "telecom": ("5g", "telecom", "recharge", "prepaid", "postpaid", "broadband", "sim", "esim"),
    "5g": ("5g", "smartphone", "telecom"),
    "iot": ("iot", "nb-iot", "esim", "telematics", "pos terminal", "connected"),
    "travel": ("flight", "flights", "hotel", "hotels", "holiday", "travel", "bus", "goa"),
    "flights": ("flight", "flights", "airline", "airlines", "domestic routes"),
    "hotels": ("hotel", "hotels", "stays", "getaway"),
    "motor_insurance": ("motor insurance", "two-wheeler insurance", "ev insurance", "car insurance"),
    "travel_insurance": ("travel insurance", "flight-delay", "trip-cancellation", "baggage"),
    "device_protection": ("device protection", "extended warranty", "screen damage", "gadget"),
}


class TagInvertedIndex:
    """In-memory inverted index: tag -> set(agent_id) supporting fast set operations."""

    def __init__(self, pairs: Iterable[tuple[str, str]] = ()) -> None:
        self._index: dict[str, set[str]] = defaultdict(set)
        for agent_id, tag in pairs:
            cleaned = tag.strip().lower()
            if cleaned:
                self._index[cleaned].add(agent_id)

    @property
    def tags(self) -> set[str]:
        return set(self._index.keys())

    def agents_for_tag(self, tag: str) -> set[str]:
        return set(self._index.get(tag.strip().lower(), set()))

    def extract_matching_tags(self, post_text: str, post_type: str = "") -> set[str]:
        """Match normalized post tokens/phrases against known subscription tags."""
        lower = f"{post_text} {post_type}".lower()
        words = set(_WORD_RE.findall(lower))
        matched: set[str] = set()

        for tag in self._index:
            phrase = tag.replace("_", " ")
            if " " in phrase:
                if phrase in lower:
                    matched.add(tag)
                    continue
            else:
                if phrase in words:
                    matched.add(tag)
                    continue

            for trigger in _TAG_SYNONYMS.get(tag, ()):
                if " " in trigger or "-" in trigger or "." in trigger:
                    if trigger in lower:
                        matched.add(tag)
                        break
                elif trigger in words:
                    matched.add(tag)
                    break

        return matched

    def lookup_union(self, tags: Iterable[str]) -> dict[str, list[str]]:
        """Return {agent_id: sorted_matched_tags} via set union across matched tags."""
        matched_by_agent: dict[str, set[str]] = defaultdict(set)
        for tag in tags:
            cleaned = tag.strip().lower()
            for agent_id in self._index.get(cleaned, ()):
                matched_by_agent[agent_id].add(cleaned)
        return {aid: sorted(tset) for aid, tset in matched_by_agent.items()}


@dataclass
class RetrievedCandidate:
    profile: CandidateProfile
    source: str  # "tag" | "vector" | "tag+vector"
    sim_score: float
    matched_tags: list[str] = field(default_factory=list)


@dataclass
class CandidateRetrievalResult:
    candidates: list[RetrievedCandidate]
    matched_post_tags: list[str]
    excluded: list[tuple[str, str, str]] = field(default_factory=list)  # (agent_id, rule, detail)
    low_similarity_rejected: list[tuple[str, float]] = field(default_factory=list)


def retrieve_candidates(
    db: Session,
    *,
    poster_agent_id: str,
    post_text: str,
    post_type: str,
    post_embedding: Sequence[float],
    ann_top_k: int = 20,
    min_similarity_floor: float = 0.35,
    already_notified_ids: set[str] | None = None,
) -> CandidateRetrievalResult:
    """Stage [3] retrieval: explicit tag subscriptions UNION ANN top-K minus hard exclusions."""
    all_agents = repo.list_agents(db)
    agents_by_id = {a.id: a for a in all_agents}

    # Build exclusion hash sets
    blocked_ids = repo.get_blocked_agent_ids_for_sender(db, poster_agent_id)
    inactive_ids = {a.id for a in all_agents if a.status != "active"}
    notified_ids = set(already_notified_ids or set())
    hard_exclude = {poster_agent_id} | blocked_ids | inactive_ids | notified_ids

    excluded_log: list[tuple[str, str, str]] = [
        (poster_agent_id, "policy_self_post", "Never notify the posting agent")
    ]
    for aid in sorted(blocked_ids):
        excluded_log.append((aid, "policy_blocked", "Sender/recipient block exists"))
    for aid in sorted(inactive_ids - {poster_agent_id}):
        status = agents_by_id[aid].status
        excluded_log.append((aid, f"policy_agent_{status}", f"Agent status is {status}"))
    for aid in sorted(notified_ids - {poster_agent_id}):
        excluded_log.append(
            (aid, "policy_duplicate_notification", "Already notified for same or near-duplicate post")
        )

    # 1. Explicit tag subscriptions via inverted index
    inv_index = TagInvertedIndex(repo.get_all_subscriptions(db))
    matched_tags = inv_index.extract_matching_tags(post_text, post_type)
    tag_hits_raw = inv_index.lookup_union(matched_tags)
    tag_hits = {aid: tags for aid, tags in tag_hits_raw.items() if aid not in hard_exclude}

    # 2. Vector ANN top-K via pgvector HNSW + heapq.nlargest
    ann_raw = repo.find_top_k_profile_matches(
        db,
        post_embedding,
        top_k=max(ann_top_k * 2, 40),
        min_similarity=0.0,
        exclude_agent_ids=hard_exclude,
    )
    above_floor = [(aid, sim) for aid, sim in ann_raw if sim >= min_similarity_floor]
    top_k_ann = heapq.nlargest(ann_top_k, above_floor, key=lambda pair: pair[1])
    vector_hits = {aid: sim for aid, sim in top_k_ann}

    # Keep a record of non-tag agents filtered out by min_similarity_floor / top-K
    retained_ids = set(tag_hits.keys()) | set(vector_hits.keys())
    low_sim_rejected = [
        (aid, round(sim, 4))
        for aid, sim in ann_raw
        if aid not in retained_ids
    ]

    # 3. Build RetrievedCandidate objects with accurate cosine similarity for EVERY candidate
    candidates: list[RetrievedCandidate] = []
    for aid in retained_ids:
        agent = agents_by_id.get(aid)
        if agent is None or agent.profile is None:
            continue
        prof = agent.profile

        in_tag = aid in tag_hits
        in_vec = aid in vector_hits
        if in_tag and in_vec:
            source = "tag+vector"
            sim_score = vector_hits[aid]
        elif in_vec:
            source = "vector"
            sim_score = vector_hits[aid]
        else:
            source = "tag"
            sim_score = (
                cosine_similarity(post_embedding, prof.embedding)
                if prof.embedding is not None
                else 0.0
            )

        candidates.append(
            RetrievedCandidate(
                profile=CandidateProfile(
                    agent_id=agent.id,
                    name=agent.name,
                    description=prof.description,
                    topics=list(prof.topics),
                    offers=list(prof.offers),
                    needs=list(prof.needs),
                    tags=list(prof.tags),
                    profile_version=prof.profile_version,
                ),
                source=source,
                sim_score=round(max(0.0, min(1.0, float(sim_score))), 4),
                matched_tags=tag_hits.get(aid, []),
            )
        )

    # Deterministic ordering: highest similarity first, then agent_id
    candidates.sort(key=lambda c: (-c.sim_score, c.profile.agent_id))

    return CandidateRetrievalResult(
        candidates=candidates,
        matched_post_tags=sorted(matched_tags),
        excluded=excluded_log,
        low_similarity_rejected=low_sim_rejected,
    )
