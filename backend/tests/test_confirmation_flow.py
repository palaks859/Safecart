from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Confirmation, Dish, Restaurant
from app.db.session import Base, get_db
from app.main import app


def _setup_app():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = TestingSessionLocal()
    db.add(Restaurant(id=1, name="Spice Hub", city="Bengaluru", is_open=True))
    db.add(Dish(id=10, restaurant_id=1, name="Chole Masala", price=250, veg=True, jain=False, allergens=["soy"]))
    db.add(Dish(id=20, restaurant_id=1, name="Royal Family Platter", price=2500, veg=True, jain=False, allergens=[]))
    db.commit()
    db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def _new_user_headers(client: TestClient, allergens: list[str] | None = None, address: str = "12 MG Road"):
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": allergens or [], "budget": 5000, "address": address},
    ).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def test_place_order_rejects_missing_and_other_user_confirmation():
    client, _ = _setup_app()
    try:
        headers_a = _new_user_headers(client)
        headers_b = _new_user_headers(client)

        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 1}, headers=headers_a)
        conf_a = client.post("/api/orders/preview", headers=headers_a).json()["confirmation_id"]

        # Missing confirmation_id
        r_missing = client.post("/api/orders/place", json={}, headers=headers_a)
        assert r_missing.status_code == 400

        # User B tries to use User A's confirmation_id
        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 1}, headers=headers_b)
        r_other = client.post("/api/orders/place", json={"confirmation_id": conf_a}, headers=headers_b)
        assert r_other.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_place_order_rejects_reused_and_expired_confirmation():
    client, SessionLocal = _setup_app()
    try:
        headers = _new_user_headers(client)
        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 1}, headers=headers)
        conf_id = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

        # First place succeeds
        r_ok = client.post("/api/orders/place", json={"confirmation_id": conf_id}, headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "PLACED"

        # Reuse must fail
        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 1}, headers=headers)
        r_reuse = client.post("/api/orders/place", json={"confirmation_id": conf_id}, headers=headers)
        assert r_reuse.status_code == 409

        # Expired confirmation must fail
        expired_conf_id = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
        db = SessionLocal()
        conf = db.query(Confirmation).filter(Confirmation.id == expired_conf_id).first()
        conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()
        db.close()

        r_exp = client.post("/api/orders/place", json={"confirmation_id": expired_conf_id}, headers=headers)
        assert r_exp.status_code == 410
    finally:
        app.dependency_overrides.clear()


def test_place_order_rejects_stale_cart_and_reruns_rules_on_profile_change():
    client, _ = _setup_app()
    try:
        headers = _new_user_headers(client, allergens=[])
        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 1}, headers=headers)
        conf_id = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

        # Modify cart quantity after preview -> stale hash
        client.post("/api/cart/items", json={"dish_id": 10, "quantity": 2}, headers=headers)
        r_stale = client.post("/api/orders/place", json={"confirmation_id": conf_id}, headers=headers)
        assert r_stale.status_code == 409

        # Preview again, then add 'soy' allergen to profile before placing -> blocked
        conf_id_2 = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
        client.put("/api/profile", json={"allergens": ["soy"]}, headers=headers)
        r_blocked = client.post("/api/orders/place", json={"confirmation_id": conf_id_2}, headers=headers)
        assert r_blocked.status_code == 400
        assert "soy" in r_blocked.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_high_value_order_requires_second_confirm():
    client, _ = _setup_app()
    try:
        headers = _new_user_headers(client)
        client.post("/api/cart/items", json={"dish_id": 20, "quantity": 1}, headers=headers)
        preview = client.post("/api/orders/preview", headers=headers).json()
        assert preview["trust_receipt"]["high_value_requires_second_confirm"] is True
        conf_id = preview["confirmation_id"]

        r_first = client.post("/api/orders/place", json={"confirmation_id": conf_id, "second_confirm": False}, headers=headers)
        assert r_first.status_code == 400

        r_second = client.post("/api/orders/place", json={"confirmation_id": conf_id, "second_confirm": True}, headers=headers)
        assert r_second.status_code == 200
        assert r_second.json()["total"] == 2500.0
    finally:
        app.dependency_overrides.clear()