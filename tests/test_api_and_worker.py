from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.config import get_settings
from app.db.models import Agent, Post
from app.db.session import get_session_factory
from app.main import app


def _admin_headers() -> dict[str, str]:
    return {"X-Admin-Key": get_settings().admin_api_key.get_secret_value()}


def test_health_and_eval_and_metrics_endpoints(seeded_test_db):
    assert str(seeded_test_db["test_db"]).endswith("_test")
    assert seeded_test_db["posts"] == 50

    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert body["postgres"] == "ok"
        assert body["worker"] == "running"

        ev = client.get("/eval/latest")
        assert ev.status_code == 200
        assert ev.json()["recommended_threshold"] == 0.65

        m = client.get("/metrics")
        assert m.status_code == 200
        assert m.json()["total_posts"] >= 50


def test_routing_inspector_for_swiggy_diwali_post(seeded_test_db):
    assert seeded_test_db["agents"] == 40

    with TestClient(app) as client:
        resp = client.get("/posts/post_01/routing")
        assert resp.status_code == 200
        data = resp.json()
        assert data["post"]["id"] == "post_01"
        assert data["model_version"]
        assert data["prompt_version"] == "judge_v1"
        assert data["total_agents"] >= 40
        assert data["judged_count"] >= 1
        assert data["threshold"] == 0.65

        status_resp = client.get("/posts/route-pending/status")
        assert status_resp.status_code == 200
        assert "phase" in status_resp.json()

        by_agent = {d["agent_id"]: d for d in data["decisions"] if d["agent_id"]}
        assert by_agent["phonepe"]["decision"] == "accepted"
        assert by_agent["hdfc_bank"]["decision"] == "accepted"
        assert by_agent["bajaj_auto"]["decision"] == "rejected"
        assert by_agent["bajaj_auto"]["rule"] == "outside_ann_top_k"


def test_agent_registration_profile_update_subscriptions_and_idempotent_post():
    unique_id = f"test_agent_{uuid.uuid4().hex[:6]}"
    idem_key = f"idem-{uuid.uuid4().hex}"
    created_post_id: str | None = None

    try:
        with TestClient(app) as client:
            # 1. Register new agent (skip_embed=true to keep test fast & zero-quota)
            reg = client.post(
                "/agents?skip_embed=true",
                json={
                    "id": unique_id,
                    "name": "Test FinTech Co",
                    "description": "Test UPI and merchant rewards platform.",
                    "topics": ["UPI payments"],
                    "offers": ["UPI cashback"],
                    "needs": ["merchant offers"],
                    "tags": ["upi", "payments"],
                },
            )
            assert reg.status_code == 201
            api_key = reg.json()["api_key"]
            assert api_key.startswith("agk_")
            assert reg.json()["agent"]["profile"]["profile_version"] == 1

            # 2. Unauthorized profile edit fails (401)
            unauth = client.put(
                f"/agents/{unique_id}/profile?skip_embed=true",
                json={
                    "description": "Updated desc",
                    "topics": ["UPI"],
                    "offers": ["cashback"],
                    "needs": ["retail"],
                    "tags": ["upi"],
                },
            )
            assert unauth.status_code == 401

            # 3. Authorized profile edit bumps profile_version -> 2
            upd = client.put(
                f"/agents/{unique_id}/profile?skip_embed=true",
                headers={"X-API-Key": api_key},
                json={
                    "description": "Updated UPI and dining rewards platform.",
                    "topics": ["UPI payments", "dining"],
                    "offers": ["UPI cashback"],
                    "needs": ["dining offers"],
                    "tags": ["upi", "dining"],
                },
            )
            assert upd.status_code == 200
            assert upd.json()["profile"]["profile_version"] == 2

            # 4. Update subscriptions
            sub = client.post(
                f"/agents/{unique_id}/subscriptions",
                headers={"X-API-Key": api_key},
                json={"tags": ["upi", "festive_offers"], "mode": "replace"},
            )
            assert sub.status_code == 200
            assert sub.json()["subscriptions"] == ["festive_offers", "upi"]

            # 5. Idempotent POST /posts (using an expired post so sync routing uses 0 LLM quota!)
            post_payload = {
                "type": "offer",
                "text": "Expired test offer for idempotency verification.",
                "valid_until": "2024-01-01T00:00:00Z",
            }
            p1 = client.post(
                "/posts?sync=true",
                headers={"X-API-Key": api_key, "Idempotency-Key": idem_key},
                json=post_payload,
            )
            assert p1.status_code == 201
            created_post_id = p1.json()["id"]
            assert p1.json()["status"] == "expired"

            # Replaying with same Idempotency-Key returns the exact same post ID
            p2 = client.post(
                "/posts?sync=true",
                headers={"X-API-Key": api_key, "Idempotency-Key": idem_key},
                json=post_payload,
            )
            assert p2.status_code == 201
            assert p2.json()["id"] == created_post_id
    finally:
        # Clean up test records so Postgres stays spotless
        with get_session_factory()() as db:
            if created_post_id:
                db.execute(delete(Post).where(Post.id == created_post_id))
            db.execute(delete(Agent).where(Agent.id == unique_id))
            db.commit()


def test_inbox_comment_and_feedback_loop(seeded_test_db):
    assert int(seeded_test_db["post_01_notifications"]) >= 2

    with TestClient(app) as client:
        # PhonePe is notified on canonical post_01 (Swiggy Diwali)
        inbox = client.get("/agents/phonepe/inbox", headers={"X-API-Key": "dev-key-phonepe"})
        assert inbox.status_code == 200
        notifs = inbox.json()["notifications"]
        p1_notifs = [n for n in notifs if n["post_id"] == "post_01"]
        assert len(p1_notifs) == 1
        notif_id = p1_notifs[0]["id"]

        # Record 'opened' feedback
        fb = client.post(
            f"/notifications/{notif_id}/feedback",
            headers={"X-API-Key": "dev-key-phonepe"},
            json={"event": "opened"},
        )
        assert fb.status_code == 201
        assert fb.json()["event"] == "opened"
