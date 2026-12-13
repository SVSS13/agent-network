"""Offline evaluation harness for Agent Network relevance routing.

Evaluates data/eval.csv comparing:
  1. Embeddings-only baseline (L2-normalized 768-dim cosine similarity)
  2. Embeddings + LLM Judge (blended score + deterministic validators)

Computes precision, recall, F1, and MCC across thresholds, plus shadow cost per post and p95 latency,
and writes structured output to data/eval_latest.json for the dashboard (/eval/latest).

Usage:
    .venv/bin/python scripts/eval.py
    .venv/bin/python scripts/eval.py --no-cache --pace-seconds 1.5
"""

from __future__ import annotations

import argparse
import csv
import json
import math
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
from app.core.vectors import cosine_similarity  # noqa: E402
from app.db import repo  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.llm.base import CandidateProfile, PostInput  # noqa: E402
from app.llm.embeddings import embed_texts  # noqa: E402
from app.llm.gemini import get_llm_client  # noqa: E402
from app.routing.judge import JudgeCache, JudgeRunner  # noqa: E402
from app.routing.scoring import ScoringWeights, compute_final_score  # noqa: E402

EMBED_THRESHOLDS = [0.45, 0.50, 0.52, 0.55, 0.58, 0.60, 0.65, 0.70]
JUDGE_THRESHOLDS = [0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    arr = np.asarray(values, dtype=np.float64)
    return round(float(np.percentile(arr, pct)), 2)


def _compute_metrics(pairs: list[dict[str, Any]], score_key: str, threshold: float, *, respect_ungrounded: bool = False) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    for row in pairs:
        truth = bool(row["relevant"])
        score = float(row[score_key])
        pred = score >= threshold
        if respect_ungrounded and row.get("ungrounded", False):
            pred = False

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
        "threshold": round(threshold, 2),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mcc": round(mcc, 4),
    }


def _pick_best(rows: list[dict[str, Any]]) -> dict[str, Any]:
    # Maximize (F1, precision, recall). On an optimal plateau of tied thresholds,
    # choose one step below the upper edge (safety margin before the recall cliff,
    # while staying more conservative against spam than the lower edge).
    best_key = max((r["f1"], r["precision"], r["recall"]) for r in rows)
    tied = sorted(
        [r for r in rows if (r["f1"], r["precision"], r["recall"]) == best_key],
        key=lambda r: r["threshold"],
    )
    if len(tied) >= 3:
        return tied[-2]
    return tied[-1]


def _get_redis_client() -> Any | None:
    try:
        import redis

        client = redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        client.ping()
        return client
    except Exception:
        return None


def resolve_default_eval_csv(project_root: Path = PROJECT_ROOT) -> Path:
    reviewed = project_root / "data" / "eval.reviewed.csv"
    if reviewed.exists():
        return reviewed
    return project_root / "data" / "eval.csv"


def summarize_review_coverage(eval_rows: list[dict[str, str]]) -> dict[str, int | bool]:
    total = len(eval_rows)
    reviewed = sum(
        1
        for r in eval_rows
        if str(r.get("human_reviewed", "")).strip().lower() == "true"
    )
    return {
        "pairs": total,
        "human_reviewed": reviewed,
        "all_reviewed": bool(total > 0 and reviewed == total),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate relevance routing on data/eval.csv.")
    parser.add_argument(
        "--eval-csv",
        type=Path,
        default=None,
        help="Path to eval CSV (defaults to data/eval.reviewed.csv if present, else data/eval.csv).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval_latest.json",
        help="Path to save structured JSON eval report.",
    )
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=1.5,
        help="Delay between uncached Gemini judge calls to stay well within free-tier RPM.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass judge cache to measure fresh live latency and token usage.",
    )
    args = parser.parse_args()
    eval_csv_path = args.eval_csv if args.eval_csv is not None else resolve_default_eval_csv()

    cfg = get_app_config()
    settings = get_settings()
    w_cfg = cfg["scoring"]["weights"]
    weights = ScoringWeights(
        llm=float(w_cfg["llm"]),
        similarity=float(w_cfg["similarity"]),
        engagement=float(w_cfg["engagement"]),
    )
    neutral_prior = float(cfg["scoring"]["neutral_engagement_prior"])
    prompt_version = str(cfg["llm"]["prompt_version"])

    # 1. Load eval CSV (uses data/eval.reviewed.csv when present)
    with eval_csv_path.open("r", encoding="utf-8", newline="") as fh:
        eval_rows = list(csv.DictReader(fh))
    if not eval_rows:
        print(f"[ERR] No rows found in {eval_csv_path}")
        return 1
    review_meta = summarize_review_coverage(eval_rows)

    grouped_by_post: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in eval_rows:
        grouped_by_post[row["post_id"]].append(row)

    session_factory = get_session_factory()
    llm = get_llm_client()
    redis_client = _get_redis_client()
    judge_runner = JudgeRunner(
        llm,
        cache=JudgeCache(
            redis_client=redis_client,
            ttl_seconds=int(cfg["llm"]["judge_cache_ttl_seconds"]),
        ),
        prompt_version=prompt_version,
        batch_size=int(cfg["llm"]["judge_batch_size"]),
        llm_relevant_threshold=float(cfg["scoring"]["threshold"]),
    )

    # 2. Load agents + posts from Postgres, embedding any unembedded eval posts once in a single batch
    with session_factory() as db:
        agents = {a.id: a for a in repo.list_agents(db)}
        posts = {}
        missing_post_ids: list[str] = []
        missing_post_texts: list[str] = []

        for pid in sorted(grouped_by_post.keys()):
            post = repo.get_post(db, pid)
            if post is None:
                raise RuntimeError(f"Eval post {pid!r} not found in Postgres; run make seed first.")
            posts[pid] = post
            if post.embedding is None:
                missing_post_ids.append(pid)
                missing_post_texts.append(post.text)

        if missing_post_ids:
            print(f"[INFO] Embedding {len(missing_post_ids)} unembedded eval posts in one batch...")
            vecs = embed_texts(missing_post_texts, llm=llm)
            for pid, vec in zip(missing_post_ids, vecs, strict=True):
                repo.update_post_embedding_and_status(
                    db, pid, embedding=vec, expected_dim=settings.embed_dim
                )
            db.commit()
            for pid in missing_post_ids:
                posts[pid] = repo.get_post(db, pid)

        # Snapshot profile embeddings and CandidateProfile DTOs out of DB session
        profile_vecs: dict[str, list[float]] = {}
        candidate_dtos: dict[str, CandidateProfile] = {}
        for aid, agent in agents.items():
            if agent.profile is None or agent.profile.embedding is None:
                raise RuntimeError(f"Agent {aid!r} missing profile embedding; run make seed first.")
            profile_vecs[aid] = list(agent.profile.embedding)
            candidate_dtos[aid] = CandidateProfile(
                agent_id=agent.id,
                name=agent.name,
                description=agent.profile.description,
                topics=list(agent.profile.topics),
                offers=list(agent.profile.offers),
                needs=list(agent.profile.needs),
                tags=list(agent.profile.tags),
                profile_version=agent.profile.profile_version,
            )

        post_snapshots = {
            pid: {
                "id": p.id,
                "agent_id": p.agent_id,
                "type": p.type,
                "text": p.text,
                "text_hash": p.text_hash,
                "embedding": list(p.embedding),
            }
            for pid, p in posts.items()
        }

    # 3. Run paced evaluation across all eval posts
    scored_pairs: list[dict[str, Any]] = []
    latencies_ms: list[float] = []
    costs_usd: list[float] = []
    prompt_tokens_list: list[int] = []
    output_tokens_list: list[int] = []
    thoughts_tokens_list: list[int] = []
    models_seen: set[str] = set()
    total_validator_events = 0
    total_cache_hits = 0
    total_batches = 0

    sorted_post_ids = sorted(grouped_by_post.keys())
    print(
        f"[INFO] Evaluating {len(eval_rows)} pairs across {len(sorted_post_ids)} posts "
        f"(cache={'off' if args.no_cache else 'on'}, pace={args.pace_seconds}s)..."
    )

    for idx, pid in enumerate(sorted_post_ids, start=1):
        p = post_snapshots[pid]
        rows = grouped_by_post[pid]
        cands = [candidate_dtos[r["agent_id"]] for r in rows]

        t0 = time.perf_counter()
        summary = judge_runner.evaluate(
            PostInput(id=p["id"], agent_id=p["agent_id"], post_type=p["type"], text=p["text"]),
            cands,
            post_hash=p["text_hash"],
            use_cache=not args.no_cache,
        )
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if summary.model_version:
            models_seen.add(summary.model_version)
        total_validator_events += len(summary.validator_events)
        total_cache_hits += summary.cache_hits
        total_batches += summary.batches_called

        if summary.batches_called > 0:
            latencies_ms.append(summary.latency_ms or wall_ms)
            costs_usd.append(summary.estimated_cost_usd)
            prompt_tokens_list.append(summary.prompt_tokens)
            output_tokens_list.append(summary.output_tokens)
            thoughts_tokens_list.append(summary.thoughts_tokens)
            if idx < len(sorted_post_ids) and args.pace_seconds > 0:
                time.sleep(args.pace_seconds)
        else:
            latencies_ms.append(wall_ms)

        ungrounded_ids = {
            ev.agent_id
            for ev in summary.validator_events
            if ev.rule == "validator_ungrounded_interest" and ev.agent_id
        }

        for r in rows:
            aid = r["agent_id"]
            sim = round(
                max(0.0, min(1.0, cosine_similarity(p["embedding"], profile_vecs[aid]))), 4
            )
            j_item = summary.items[aid]
            blended = compute_final_score(
                llm_score=j_item.score,
                sim_score=sim,
                engagement_rate=neutral_prior,
                weights=weights,
            )
            scored_pairs.append(
                {
                    "post_id": pid,
                    "agent_id": aid,
                    "relevant": r["relevant"].strip().lower() == "true",
                    "why": r["why"],
                    "sim_score": sim,
                    "llm_score": round(float(j_item.score), 4),
                    "judge_relevant": bool(j_item.relevant),
                    "final_score": blended,
                    "matched_interest": j_item.matched_interest,
                    "reason": j_item.reason,
                    "ungrounded": aid in ungrounded_ids,
                }
            )

        print(
            f"  [{idx:02d}/{len(sorted_post_ids):02d}] {pid} "
            f"model={summary.model_version or 'cache'} batches={summary.batches_called} "
            f"cache_hits={summary.cache_hits} cost=${summary.estimated_cost_usd:.6f} "
            f"latency={summary.latency_ms or wall_ms:.1f}ms"
        )

    # 4. Sweep thresholds for both Embeddings-Only and Embeddings+Judge
    embed_sweep = [_compute_metrics(scored_pairs, "sim_score", t) for t in EMBED_THRESHOLDS]
    judge_sweep = [
        _compute_metrics(scored_pairs, "final_score", t, respect_ungrounded=True)
        for t in JUDGE_THRESHOLDS
    ]
    best_embed = _pick_best(embed_sweep)
    best_judge = _pick_best(judge_sweep)

    chosen_t = best_judge["threshold"]
    false_positives = [
        {
            "post_id": p["post_id"],
            "agent_id": p["agent_id"],
            "final_score": p["final_score"],
            "llm_score": p["llm_score"],
            "sim_score": p["sim_score"],
            "matched_interest": p["matched_interest"],
            "reason": p["reason"],
            "expected_why": p["why"],
        }
        for p in scored_pairs
        if (not p["relevant"]) and (not p["ungrounded"]) and p["final_score"] >= chosen_t
    ]
    false_negatives = [
        {
            "post_id": p["post_id"],
            "agent_id": p["agent_id"],
            "final_score": p["final_score"],
            "llm_score": p["llm_score"],
            "sim_score": p["sim_score"],
            "matched_interest": p["matched_interest"],
            "reason": p["reason"],
            "expected_why": p["why"],
        }
        for p in scored_pairs
        if p["relevant"] and (p["ungrounded"] or p["final_score"] < chosen_t)
    ]

    injection_fp = sum(1 for fp in false_positives if fp["post_id"] == "post_48")
    total_cost = round(sum(costs_usd), 6)
    avg_cost = round(total_cost / len(sorted_post_ids), 6) if sorted_post_ids else 0.0

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "eval_csv": str(eval_csv_path.relative_to(PROJECT_ROOT))
            if eval_csv_path.is_relative_to(PROJECT_ROOT)
            else str(eval_csv_path),
            "posts": len(sorted_post_ids),
            "pairs": len(scored_pairs),
            "positives": sum(1 for p in scored_pairs if p["relevant"]),
            "negatives": sum(1 for p in scored_pairs if not p["relevant"]),
            "human_reviewed": int(review_meta["human_reviewed"]),
            "all_reviewed": bool(review_meta["all_reviewed"]),
        },
        "config": {
            "models_seen": sorted(models_seen),
            "prompt_version": prompt_version,
            "embed_model": settings.embed_model,
            "embed_dim": settings.embed_dim,
            "weights": {
                "llm": weights.llm,
                "similarity": weights.similarity,
                "engagement": weights.engagement,
            },
            "neutral_prior": neutral_prior,
        },
        "operational": {
            "batches_called": total_batches,
            "cache_hits": total_cache_hits,
            "validator_events": total_validator_events,
            "injection_false_positives": injection_fp,
            "total_estimated_cost_usd": total_cost,
            "avg_cost_per_post_usd": avg_cost,
            "avg_prompt_tokens_per_post": round(float(np.mean(prompt_tokens_list)), 1)
            if prompt_tokens_list
            else 0.0,
            "avg_output_tokens_per_post": round(float(np.mean(output_tokens_list)), 1)
            if output_tokens_list
            else 0.0,
            "avg_thoughts_tokens_per_post": round(float(np.mean(thoughts_tokens_list)), 1)
            if thoughts_tokens_list
            else 0.0,
            "avg_latency_ms": round(float(np.mean(latencies_ms)), 2) if latencies_ms else 0.0,
            "p50_latency_ms": _percentile(latencies_ms, 50),
            "p95_latency_ms": _percentile(latencies_ms, 95),
        },
        "recommended_threshold": chosen_t,
        "comparison": {
            "embeddings_only_best": best_embed,
            "embeddings_plus_judge_best": best_judge,
            "delta_precision": round(best_judge["precision"] - best_embed["precision"], 4),
            "delta_recall": round(best_judge["recall"] - best_embed["recall"], 4),
            "delta_f1": round(best_judge["f1"] - best_embed["f1"], 4),
        },
        "embeddings_only_sweep": embed_sweep,
        "embeddings_plus_judge_sweep": judge_sweep,
        "error_analysis": {
            "threshold": chosen_t,
            "false_positives": false_positives,
            "false_negatives": false_negatives,
        },
    }

    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # 5. Print readable summary tables
    print("\n" + "=" * 86)
    print("EVALUATION REPORT: EMBEDDINGS-ONLY vs EMBEDDINGS + LLM JUDGE")
    print("=" * 86)
    print(
        f"Dataset: {report['dataset']['pairs']} pairs across {report['dataset']['posts']} posts "
        f"({report['dataset']['positives']} pos / {report['dataset']['negatives']} neg)"
    )
    print(
        f"Models:  {', '.join(report['config']['models_seen']) or 'cached'} | "
        f"Prompt: {prompt_version} | Embed: {settings.embed_model} ({settings.embed_dim}d)"
    )

    print("\n--- Baseline A: Embeddings-Only (cosine similarity) ---")
    print(f"{'Thresh':>7} | {'TP':>3} {'FP':>3} {'TN':>3} {'FN':>3} | {'Prec':>7} {'Rec':>7} {'F1':>7}")
    for r in embed_sweep:
        mark = " *" if r["threshold"] == best_embed["threshold"] else ""
        print(
            f"{r['threshold']:7.2f} | {r['tp']:3d} {r['fp']:3d} {r['tn']:3d} {r['fn']:3d} | "
            f"{r['precision']:7.3f} {r['recall']:7.3f} {r['f1']:7.3f}{mark}"
        )

    print("\n--- System B: Embeddings + LLM Judge (0.5*llm + 0.3*sim + 0.2*eng) ---")
    print(f"{'Thresh':>7} | {'TP':>3} {'FP':>3} {'TN':>3} {'FN':>3} | {'Prec':>7} {'Rec':>7} {'F1':>7}")
    for r in judge_sweep:
        mark = " *" if r["threshold"] == best_judge["threshold"] else ""
        print(
            f"{r['threshold']:7.2f} | {r['tp']:3d} {r['fp']:3d} {r['tn']:3d} {r['fn']:3d} | "
            f"{r['precision']:7.3f} {r['recall']:7.3f} {r['f1']:7.3f}{mark}"
        )

    print("\n--- Side-by-Side Comparison (Best Thresholds) ---")
    print(
        f"  Embeddings-Only     (t={best_embed['threshold']:.2f}): "
        f"P={best_embed['precision']:.3f}  R={best_embed['recall']:.3f}  F1={best_embed['f1']:.3f}"
    )
    print(
        f"  Embeddings + Judge  (t={best_judge['threshold']:.2f}): "
        f"P={best_judge['precision']:.3f}  R={best_judge['recall']:.3f}  F1={best_judge['f1']:.3f}"
    )
    print(
        f"  Gain (Judge - Emb): "
        f"dP={report['comparison']['delta_precision']:+.3f}  "
        f"dR={report['comparison']['delta_recall']:+.3f}  "
        f"dF1={report['comparison']['delta_f1']:+.3f}"
    )

    op = report["operational"]
    print("\n--- Cost & Latency ---")
    print(
        f"  Shadow cost/post: ${op['avg_cost_per_post_usd']:.6f} "
        f"(total: ${op['total_estimated_cost_usd']:.6f}, "
        f"avg tokens: {op['avg_prompt_tokens_per_post']:.0f} in / "
        f"{op['avg_output_tokens_per_post']:.0f} out / "
        f"{op['avg_thoughts_tokens_per_post']:.0f} think)"
    )
    print(
        f"  Latency: avg={op['avg_latency_ms']:.1f}ms  "
        f"p50={op['p50_latency_ms']:.1f}ms  p95={op['p95_latency_ms']:.1f}ms"
    )
    print(
        f"  Safety: injection_fp={op['injection_false_positives']} | "
        f"validator_events={op['validator_events']}"
    )
    print(f"  Saved report -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
