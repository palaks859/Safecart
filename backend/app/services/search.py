import math
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Dish, Restaurant


def _parse_lat_lng(coord: str) -> tuple[float, float] | None:
    if not coord or "," not in coord:
        return None
    try:
        lat_s, lng_s = coord.split(",", 1)
        return float(lat_s.strip()), float(lng_s.strip())
    except ValueError:
        return None


def haversine_km(coord_a: str, coord_b: str) -> float:
    a = _parse_lat_lng(coord_a)
    b = _parse_lat_lng(coord_b)
    if not a or not b:
        return 3.0  # fallback assumed distance in km when coordinates are missing

    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def calculate_travel_minutes(user_location: str, restaurant_location: str) -> int:
    dist_km = haversine_km(user_location, restaurant_location)
    speed_kmph = max(settings.AVERAGE_DELIVERY_SPEED_KMPH, 1.0)
    return max(5, int(math.ceil((dist_km / speed_kmph) * 60.0)))


def search_restaurants(
    db: Session,
    user_location: str = "",
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    limit: int = 20,
) -> list[dict]:
    query = db.query(Restaurant)
    if city:
        query = query.filter(Restaurant.city.ilike(city.strip()))
    if cuisine:
        query = query.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        query = query.filter(Restaurant.rating >= min_rating)

    restaurants = query.order_by(Restaurant.rating.desc()).all()
    results: list[dict] = []

    for r in restaurants:
        dish_q = db.query(Dish).filter(Dish.restaurant_id == r.id)
        if veg_only:
            dish_q = dish_q.filter(Dish.veg.is_(True))
        if max_price is not None:
            dish_q = dish_q.filter(Dish.price <= max_price)
        matching_dishes = dish_q.all()
        if not matching_dishes:
            continue

        travel_min = calculate_travel_minutes(user_location, r.location)
        min_prep = min(d.prep_time for d in matching_dishes)
        eta_min = min_prep + travel_min

        if max_eta is not None and eta_min > max_eta:
            continue

        results.append(
            {
                "id": r.id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "rating": r.rating,
                "is_open": r.is_open,
                "opening_details": r.opening_details,
                "eta_minutes": eta_min,
                "travel_minutes": travel_min,
                "min_dish_price": min(d.price for d in matching_dishes),
                "matching_dish_count": len(matching_dishes),
            }
        )
        if len(results) >= limit:
            break

    return results


def get_menu(db: Session, restaurant_id: int, user_location: str = "") -> dict | None:
    r = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not r:
        return None
    travel_min = calculate_travel_minutes(user_location, r.location)
    dishes = db.query(Dish).filter(Dish.restaurant_id == r.id).order_by(Dish.id.asc()).all()
    return {
        "restaurant": {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "rating": r.rating,
            "is_open": r.is_open,
            "opening_details": r.opening_details,
            "travel_minutes": travel_min,
        },
        "dishes": [
            {
                "id": d.id,
                "name": d.name,
                "price": d.price,
                "veg": d.veg,
                "jain": d.jain,
                "contains_egg": d.contains_egg,
                "spice": d.spice,
                "allergens": d.allergens,
                "prep_time": d.prep_time,
                "eta_minutes": d.prep_time + travel_min,
            }
            for d in dishes
        ],
    }