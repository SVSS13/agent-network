"""pgvector HNSW retrieval latency benchmark (latency only, no LLM calls).

Creates a session-local TEMPORARY table (never touches real agent tables),
inserts N synthetic 768-dim L2-normalized vectors for N in (1000, 5000, 20000),
builds an HNSW cosine index matching production DDL (m=16, ef_construction=64),
times 200 top-20 cosine queries per size, drops the temp table, and writes
structured results to data/bench_latest.json.

IMPORTANT: Synthetic random unit vectors measure query latency and index build
time only — they do NOT measure semantic retrieval recall.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_settings  # noqa: E402

DEFAULT_SIZES = (1000, 5000, 20000)
DEFAULT_QUERIES = 200
DEFAULT_TOP_K = 20
DEFAULT_DIM = 768
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "bench_latest.json"

LATENCY_ONLY_NOTE = (
    "Synthetic random 768-d unit vectors measure pgvector HNSW query latency and "
    "index build time only — NOT retrieval recall."
)


def _psycopg_dsn(database_url: str) -> str:
    return database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _generate_unit_vectors(n: int, dim: int, rng: np.random.Generator) -> np.ndarray:
    mat = rng.standard_normal((n, dim), dtype=np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    return mat / norms


def _vec_to_pg_literal(vec: np.ndarray) -> str:
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


def benchmark_size(
    conn: psycopg.Connection,
    *,
    n_vectors: int,
    dim: int,
    n_queries: int,
    top_k: int,
    seed: int,
) -> dict[str, Any]:
    rng = np.random.default_rng(seed + n_vectors)
    vectors = _generate_unit_vectors(n_vectors, dim, rng)
    query_vecs = _generate_unit_vectors(n_queries + 10, dim, rng)
    query_literals = [_vec_to_pg_literal(v) for v in query_vecs]

    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS _bench_vectors")
        cur.execute(
            f"CREATE TEMP TABLE _bench_vectors ("
            f"  id INTEGER PRIMARY KEY, "
            f"  embedding vector({dim}) NOT NULL"
            f")"
        )
    conn.commit()

    try:
        # 1. Bulk insert via COPY for fast setup
        t_ins0 = time.perf_counter()
        with conn.cursor() as cur:
            with cur.copy("COPY _bench_vectors (id, embedding) FROM STDIN") as copy:
                for idx in range(n_vectors):
                    copy.write_row((idx + 1, _vec_to_pg_literal(vectors[idx])))
        conn.commit()
        insert_ms = round((time.perf_counter() - t_ins0) * 1000.0, 2)

        # 2. Build HNSW cosine index matching production DDL
        t_idx0 = time.perf_counter()
        with conn.cursor() as cur:
            cur.execute(
                "CREATE INDEX _bench_vectors_hnsw_idx ON _bench_vectors "
                "USING hnsw (embedding vector_cosine_ops) "
                "WITH (m = 16, ef_construction = 64)"
            )
            cur.execute("ANALYZE _bench_vectors")
        conn.commit()
        index_build_ms = round((time.perf_counter() - t_idx0) * 1000.0, 2)

        # Verify planner uses HNSW index scan
        with conn.cursor() as cur:
            cur.execute(
                "EXPLAIN SELECT id, 1 - (embedding <=> %s::vector) AS sim "
                "FROM _bench_vectors ORDER BY embedding <=> %s::vector LIMIT %s",
                (query_literals[0], query_literals[0], top_k),
            )
            plan_lines = [row[0] for row in cur.fetchall()]
        uses_hnsw = any("Index Scan using _bench_vectors_hnsw_idx" in line for line in plan_lines)

        # 3. Warmup (10 queries) + timed run (n_queries top-K queries)
        sql = (
            "SELECT id, 1 - (embedding <=> %s::vector) AS sim "
            "FROM _bench_vectors ORDER BY embedding <=> %s::vector LIMIT %s"
        )
        with conn.cursor() as cur:
            for q_lit in query_literals[:10]:
                cur.execute(sql, (q_lit, q_lit, top_k))
                cur.fetchall()

            latencies_ms: list[float] = []
            for q_lit in query_literals[10 : 10 + n_queries]:
                t_q0 = time.perf_counter()
                cur.execute(sql, (q_lit, q_lit, top_k))
                rows = cur.fetchall()
                dt_ms = (time.perf_counter() - t_q0) * 1000.0
                if len(rows) != top_k:
                    raise RuntimeError(f"Expected {top_k} rows, got {len(rows)}")
                latencies_ms.append(dt_ms)

        arr = np.asarray(latencies_ms, dtype=np.float64)
        return {
            "n_vectors": n_vectors,
            "dim": dim,
            "top_k": top_k,
            "queries_timed": n_queries,
            "uses_hnsw_index": uses_hnsw,
            "insert_ms": insert_ms,
            "index_build_ms": index_build_ms,
            "query_mean_ms": round(float(np.mean(arr)), 3),
            "query_p50_ms": round(float(np.percentile(arr, 50)), 3),
            "query_p95_ms": round(float(np.percentile(arr, 95)), 3),
            "query_max_ms": round(float(np.max(arr)), 3),
        }
    finally:
        with conn.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS _bench_vectors")
        conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark pgvector HNSW top-20 query latency on synthetic 768-d vectors."
    )
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=list(DEFAULT_SIZES),
        help="Vector counts to benchmark (default: 1000 5000 20000).",
    )
    parser.add_argument("--queries", type=int, default=DEFAULT_QUERIES)
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--dim", type=int, default=DEFAULT_DIM)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    dsn = _psycopg_dsn(get_settings().database_url.get_secret_value())
    results: list[dict[str, Any]] = []

    print("pgvector HNSW Retrieval Scale Benchmark (TEMPORARY table — real tables untouched)")
    print(f"NOTE: {LATENCY_ONLY_NOTE}\n")

    with psycopg.connect(dsn) as conn:
        for n in args.sizes:
            res = benchmark_size(
                conn,
                n_vectors=n,
                dim=args.dim,
                n_queries=args.queries,
                top_k=args.top_k,
                seed=args.seed,
            )
            results.append(res)
            print(
                f"  N={res['n_vectors']:6d} | insert={res['insert_ms']:8.1f}ms | "
                f"index_build={res['index_build_ms']:8.1f}ms | "
                f"p50={res['query_p50_ms']:6.3f}ms | p95={res['query_p95_ms']:6.3f}ms | "
                f"hnsw={res['uses_hnsw_index']}"
            )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": LATENCY_ONLY_NOTE,
        "measures_recall": False,
        "index_spec": "hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
        "dim": args.dim,
        "top_k": args.top_k,
        "queries_per_size": args.queries,
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"\nSaved benchmark report -> {args.output}")
    print(f"Reminder: {LATENCY_ONLY_NOTE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
