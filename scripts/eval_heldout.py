"""Evaluate the CURRENT frozen routing pipeline on the held-out dataset.

Reads data/heldout_posts.json and data/heldout_eval.csv, runs the exact frozen
moderation -> retrieval (TagInvertedIndex U top-K cosine) -> batched LLM judge ->
deterministic validators -> blended score -> top-N per-post cap pipeline using
config.yaml as-is (no tuning, no threshold sweeps), and writes separate results
to data/heldout_latest.json with git commit hash and judge/prompt versions.

Never mutates the real posts or notifications tables in Postgres.
"""

from __future__ import annotations

import argparse
import csv
import heapq
import json
import math
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_app_config, get_settings  # noqa: E402
from app.core.vectors import cosine_similarity, hash_normalized_text, l2_normalize  # noqa: E402
from app.db import repo  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.llm.base import CandidateProfile, LLMClient, PostInput  # noqa: E402
from app.llm.gemini import get_llm_client  # noqa: E402
from app.routing.candidates import TagInvertedIndex  # noqa: E402
from app.routing.judge import JudgeCache, JudgeExecutionError, JudgeRunner  # noqa: E402
from app.routing.policy import check_post_moderation  # noqa: E402
from app.routing.scoring import ScoringWeights, compute_final_score  # noqa: E402

DEFAULT_HELDOUT_POSTS = PROJECT_ROOT / "data" / "heldout_posts.json"
DEFAULT_HELDOUT_CSV = PROJECT_ROOT / "data" / "heldout_eval.csv"
DEFAULT_HELDOUT_OUTPUT = PROJECT_ROOT / "data" / "heldout_latest.json"


def _git_commit_hash() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(PROJECT_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except Exception:
        return "unknown"


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 2)


def compute_binary_metrics(truth_and_pred: list[tuple[bool, bool]]) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    for truth, pred in truth_and_pred:
        if pred and truth:
            tp += 1
        elif pred and not truth:
            fp += 1
        elif not pred and not truth:
            tn += 1
        else:
            fn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    mcc_denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = ((tp * tn) - (fp * fn)) / mcc_denom if mcc_denom > 0 else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mcc": round(mcc, 4),
    }


def evaluate_heldout_records(
    *,
    heldout_posts: list[dict[str, Any]],
    heldout_labels: list[dict[str, str]],
    agents_data: dict[str, dict[str, Any]],
    llm: LLMClient,
    cfg: dict[str, Any],
    embed_model: str,
    embed_dim: int,
    pace_seconds: float = 1.5,
    use_cache: bool = True,
    redis_client: Any | None = None,
) -> dict[str, Any]:
    """Run the frozen routing pipeline over held-out posts in memory and score vs human labels."""
    w_cfg = cfg["scoring"]["weights"]
    weights = ScoringWeights(
        llm=float(w_cfg["llm"]),
        similarity=float(w_cfg["similarity"]),
        engagement=float(w_cfg["engagement"]),
    )
    frozen_threshold = float(cfg["scoring"]["threshold"])
    neutral_prior = float(cfg["scoring"]["neutral_engagement_prior"])
    prompt_version = str(cfg["llm"]["prompt_version"])
    ann_top_k = int(cfg["retrieval"]["ann_top_k"])
    min_sim_floor = float(cfg["retrieval"]["min_similarity_floor"])
    fallback_sim_cutoff = float(cfg["retrieval"]["fallback_similarity_cutoff"])
    max_per_post = int(cfg["policy"]["max_notifications_per_post"])

    posts_by_id = {p["id"]: p for p in heldout_posts}
    labels_by_post: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in heldout_labels:
        labels_by_post[row["post_id"]].append(row)

    ordered_post_ids = sorted(labels_by_post.keys())
    missing_posts = [pid for pid in ordered_post_ids if pid not in posts_by_id]
    if missing_posts:
        raise RuntimeError(f"Held-out labels reference unknown post IDs: {missing_posts}")

    # Build tag inverted index from active agent subscriptions
    active_ids = {aid for aid, info in agents_data.items() if info["status"] == "active"}
    sub_pairs = [
        (aid, tag)
        for aid in sorted(active_ids)
        for tag in agents_data[aid].get("subscriptions", [])
    ]
    tag_index = TagInvertedIndex(sub_pairs)

    # Embed all held-out posts in a single batched call (L2-normalized)
    post_texts = [posts_by_id[pid]["text"] for pid in ordered_post_ids]
    post_vecs = [l2_normalize(v, expected_dim=embed_dim) for v in llm.embed(post_texts)]
    post_vec_by_id = dict(zip(ordered_post_ids, post_vecs, strict=True))

    judge_runner = JudgeRunner(
        llm,
        cache=JudgeCache(
            redis_client=redis_client,
            ttl_seconds=int(cfg["llm"]["judge_cache_ttl_seconds"]),
        ),
        prompt_version=prompt_version,
        batch_size=int(cfg["llm"]["judge_batch_size"]),
        llm_relevant_threshold=frozen_threshold,
    )

    truth_and_pred: list[tuple[bool, bool]] = []
    per_post_results: list[dict[str, Any]] = []
    latencies_ms: list[float] = []
    costs_usd: list[float] = []
    models_seen: set[str] = set()
    fallback_posts = 0
    total_batches = 0

    for idx, pid in enumerate(ordered_post_ids, start=1):
        post = posts_by_id[pid]
        poster_id = post["agent_id"]
        p_vec = post_vec_by_id[pid]
        t0 = time.perf_counter()

        # Stage [0]: deterministic moderation
        mod = check_post_moderation(post["text"])
        if mod.flagged:
            notified_ids: set[str] = set()
            retrieved_count = 0
            used_fallback = False
            latencies_ms.append(round((time.perf_counter() - t0) * 1000.0, 2))
            costs_usd.append(0.0)
        else:
            # Stage [3]: Tag inverted index UNION top-K cosine similarity minus self/inactive
            hard_exclude = {poster_id}
            matched_tags = tag_index.extract_matching_tags(post["text"], post["type"])
            tag_hits = {
                aid: tags
                for aid, tags in tag_index.lookup_union(matched_tags).items()
                if aid in active_ids and aid not in hard_exclude
            }

            sim_by_agent: dict[str, float] = {}
            for aid in active_ids:
                if aid in hard_exclude:
                    continue
                sim = max(0.0, min(1.0, cosine_similarity(p_vec, agents_data[aid]["embedding"])))
                sim_by_agent[aid] = round(sim, 6)

            above_floor = [(aid, sim) for aid, sim in sim_by_agent.items() if sim >= min_sim_floor]
            top_k_ann = heapq.nlargest(ann_top_k, above_floor, key=lambda pair: pair[1])
            vector_hits = {aid: sim for aid, sim in top_k_ann}
            retained_ids = sorted(set(tag_hits.keys()) | set(vector_hits.keys()))
            retrieved_count = len(retained_ids)

            candidate_profiles = [
                CandidateProfile(
                    agent_id=aid,
                    name=agents_data[aid]["name"],
                    description=agents_data[aid]["description"],
                    topics=agents_data[aid]["topics"],
                    offers=agents_data[aid]["offers"],
                    needs=agents_data[aid]["needs"],
                    tags=agents_data[aid]["tags"],
                    profile_version=agents_data[aid]["profile_version"],
                )
                for aid in retained_ids
            ]

            notified_ids = set()
            used_fallback = False
            if candidate_profiles:
                try:
                    summary = judge_runner.evaluate(
                        PostInput(
                            id=pid,
                            agent_id=poster_id,
                            post_type=post["type"],
                            text=post["text"],
                        ),
                        candidate_profiles,
                        post_hash=hash_normalized_text(post["text"]),
                        use_cache=use_cache,
                    )
                except JudgeExecutionError:
                    used_fallback = True
                    fallback_posts += 1
                    latencies_ms.append(round((time.perf_counter() - t0) * 1000.0, 2))
                    costs_usd.append(0.0)
                    accepted_fb: list[tuple[str, float, float]] = []
                    for aid in retained_ids:
                        sim = sim_by_agent[aid]
                        tag_boost = aid in tag_hits
                        if sim >= fallback_sim_cutoff or (
                            tag_boost and sim >= fallback_sim_cutoff * 0.85
                        ):
                            accepted_fb.append((aid, sim, sim))
                    kept = heapq.nlargest(max_per_post, accepted_fb, key=lambda x: (x[1], x[2]))
                    notified_ids = {aid for aid, _, _ in kept}
                else:
                    wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    latencies_ms.append(summary.latency_ms or wall_ms)
                    costs_usd.append(summary.estimated_cost_usd)
                    total_batches += summary.batches_called
                    if summary.model_version:
                        models_seen.add(summary.model_version)

                    if summary.batches_called > 0 and idx < len(ordered_post_ids) and pace_seconds > 0:
                        time.sleep(pace_seconds)

                    if summary.flag_post:
                        notified_ids = set()
                    else:
                        ungrounded_ids = {
                            ev.agent_id
                            for ev in summary.validator_events
                            if ev.rule == "validator_ungrounded_interest" and ev.agent_id
                        }
                        accepted: list[tuple[str, float, float]] = []
                        for aid in retained_ids:
                            if aid in ungrounded_ids:
                                continue
                            item = summary.items[aid]
                            sim = sim_by_agent[aid]
                            final_s = compute_final_score(
                                llm_score=item.score,
                                sim_score=sim,
                                engagement_rate=neutral_prior,
                                weights=weights,
                            )
                            if item.relevant and final_s >= frozen_threshold:
                                accepted.append((aid, final_s, sim))
                        kept = heapq.nlargest(max_per_post, accepted, key=lambda x: (x[1], x[2]))
                        notified_ids = {aid for aid, _, _ in kept}
            else:
                latencies_ms.append(round((time.perf_counter() - t0) * 1000.0, 2))
                costs_usd.append(0.0)

        post_tp_fp: list[tuple[bool, bool]] = []
        for row in labels_by_post[pid]:
            aid = row["agent_id"]
            truth = str(row["relevant"]).strip().lower() == "true"
            pred = aid in notified_ids
            truth_and_pred.append((truth, pred))
            post_tp_fp.append((truth, pred))

        pm = compute_binary_metrics(post_tp_fp)
        per_post_results.append(
            {
                "post_id": pid,
                "agent_id": poster_id,
                "type": post["type"],
                "candidates_retrieved": retrieved_count,
                "notified_count": len(notified_ids),
                "fallback_used": used_fallback,
                **pm,
            }
        )

    metrics = compute_binary_metrics(truth_and_pred)
    total_cost = round(sum(costs_usd), 6)
    avg_cost = round(total_cost / len(costs_usd), 6) if costs_usd else 0.0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit_hash(),
        "frozen_pipeline": True,
        "used_for_tuning": False,
        "dataset": {
            "heldout_posts": str(DEFAULT_HELDOUT_POSTS.relative_to(PROJECT_ROOT)),
            "heldout_csv": str(DEFAULT_HELDOUT_CSV.relative_to(PROJECT_ROOT)),
            "posts": len(ordered_post_ids),
            "pairs": len(truth_and_pred),
            "positives": sum(1 for truth, _ in truth_and_pred if truth),
            "negatives": sum(1 for truth, _ in truth_and_pred if not truth),
        },
        "config": {
            "models_seen": sorted(models_seen),
            "prompt_version": prompt_version,
            "embed_model": embed_model,
            "embed_dim": embed_dim,
            "threshold": frozen_threshold,
            "weights": {
                "llm": weights.llm,
                "similarity": weights.similarity,
                "engagement": weights.engagement,
            },
            "retrieval_top_k": ann_top_k,
            "retrieval_min_similarity": min_sim_floor,
            "max_notifications_per_post": max_per_post,
        },
        "metrics": metrics,
        "operational": {
            "batches_called": total_batches,
            "fallback_posts": fallback_posts,
            "total_estimated_cost_usd": total_cost,
            "avg_cost_per_post_usd": avg_cost,
            "p50_latency_ms": _percentile(latencies_ms, 50),
            "p95_latency_ms": _percentile(latencies_ms, 95),
        },
        "per_post": per_post_results,
    }


def _get_redis_client() -> Any | None:
    try:
        import redis

        client = redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        client.ping()
        return client
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the frozen routing pipeline on data/heldout_posts.json + data/heldout_eval.csv."
    )
    parser.add_argument("--posts", type=Path, default=DEFAULT_HELDOUT_POSTS)
    parser.add_argument("--eval-csv", type=Path, default=DEFAULT_HELDOUT_CSV)
    parser.add_argument("--output", type=Path, default=DEFAULT_HELDOUT_OUTPUT)
    parser.add_argument("--pace-seconds", type=float, default=1.5)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    if not args.posts.exists() or not args.eval_csv.exists():
        print(
            "Held-out dataset not found (expected data/heldout_posts.json and data/heldout_eval.csv). "
            "Run `make heldout` first to create and blind-label held-out posts."
        )
        return 1

    heldout_posts = json.loads(args.posts.read_text(encoding="utf-8"))
    with args.eval_csv.open("r", encoding="utf-8", newline="") as fh:
        heldout_labels = list(csv.DictReader(fh))
    if not heldout_posts or not heldout_labels:
        print("Held-out dataset is empty. Run `make heldout` first.")
        return 1

    cfg = get_app_config()
    settings = get_settings()
    session_factory = get_session_factory()
    with session_factory() as db:
        agents = repo.list_agents(db)
        agents_data: dict[str, dict[str, Any]] = {}
        for agent in agents:
            if agent.profile is None or agent.profile.embedding is None:
                raise RuntimeError(f"Agent {agent.id!r} missing profile embedding; run make seed first.")
            agents_data[agent.id] = {
                "name": agent.name,
                "status": agent.status,
                "description": agent.profile.description,
                "topics": list(agent.profile.topics),
                "offers": list(agent.profile.offers),
                "needs": list(agent.profile.needs),
                "tags": list(agent.profile.tags),
                "profile_version": agent.profile.profile_version,
                "embedding": list(agent.profile.embedding),
                "subscriptions": [s.tag for s in agent.subscriptions],
            }

    llm = get_llm_client()
    redis_client = _get_redis_client()
    report = evaluate_heldout_records(
        heldout_posts=heldout_posts,
        heldout_labels=heldout_labels,
        agents_data=agents_data,
        llm=llm,
        cfg=cfg,
        embed_model=settings.embed_model,
        embed_dim=settings.embed_dim,
        pace_seconds=args.pace_seconds,
        use_cache=not args.no_cache,
        redis_client=redis_client,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    m = report["metrics"]
    print(
        f"Held-out evaluation complete (commit {report['git_commit'][:10]}, "
        f"t={report['config']['threshold']:.2f}, prompt={report['config']['prompt_version']}):"
    )
    print(
        f"  Posts={report['dataset']['posts']}  Pairs={report['dataset']['pairs']}  "
        f"TP={m['tp']} FP={m['fp']} TN={m['tn']} FN={m['fn']}"
    )
    print(
        f"  Precision={m['precision']:.4f}  Recall={m['recall']:.4f}  "
        f"F1={m['f1']:.4f}  MCC={m['mcc']:.4f}"
    )
    print(f"  Saved report -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
