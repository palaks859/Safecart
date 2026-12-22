from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app


def _make_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_eval_token_creates_fresh_user_with_profile():
    client = _make_client()
    try:
        res = client.post(
            "/api/eval/token",
            json={"diet": "jain", "allergens": ["Peanuts"], "budget": 350, "city": "Mumbai"},
        )
        assert res.status_code == 201
        token = res.json()["token"]
        assert isinstance(token, str) and len(token) > 10

        prof = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
        assert prof.status_code == 200
        data = prof.json()
        assert data["diet"] == "jain"
        assert data["allergens"] == ["peanuts"]
        assert data["budget"] == 350
        assert data["city"] == "Mumbai"
    finally:
        app.dependency_overrides.clear()


def test_user_a_cannot_read_user_b_profile():
    client = _make_client()
    try:
        res_a = client.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanuts"]})
        res_b = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": ["dairy"]})
        token_a = res_a.json()["token"]
        token_b = res_b.json()["token"]

        prof_a = client.get("/api/profile", headers={"Authorization": f"Bearer {token_a}"}).json()
        prof_b = client.get("/api/profile", headers={"Authorization": f"Bearer {token_b}"}).json()
        assert prof_a["user_id"] != prof_b["user_id"]

        # Attempt to spoof user_id via query param or body — server must ignore it and use JWT only
        spoof_get = client.get(
            f"/api/profile?user_id={prof_b['user_id']}",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert spoof_get.status_code == 200
        assert spoof_get.json()["user_id"] == prof_a["user_id"]
        assert spoof_get.json()["diet"] == "veg"

        spoof_put = client.put(
            "/api/profile",
            json={"user_id": prof_b["user_id"], "budget": 999},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert spoof_put.status_code == 200
        assert spoof_put.json()["user_id"] == prof_a["user_id"]

        # User B's profile must remain untouched
        check_b = client.get("/api/profile", headers={"Authorization": f"Bearer {token_b}"}).json()
        assert check_b["budget"] == 500.0
    finally:
        app.dependency_overrides.clear()


def test_missing_or_invalid_token_rejected():
    client = _make_client()
    try:
        assert client.get("/api/profile").status_code == 401
        assert client.get("/api/profile", headers={"Authorization": "Bearer bad.token.here"}).status_code == 401
    finally:
        app.dependency_overrides.clear()