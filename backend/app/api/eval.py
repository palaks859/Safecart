import secrets
from typing import Literal
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.security import create_access_token, hash_password
from app.db.models import Profile, User
from app.db.session import get_db

router = APIRouter(prefix="/api/eval", tags=["eval"])

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: float = 500.0
    address: str = "Eval Test Address"
    location: str = "12.9716,77.5946"
    city: str = "Bengaluru"


class EvalTokenResponse(BaseModel):
    token: str


@router.post("/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
def create_eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)):
    unique = secrets.token_hex(6)
    email = f"eval_{unique}@safecart.local"
    random_password = secrets.token_urlsafe(16)

    user = User(email=email, password_hash=hash_password(random_password))
    db.add(user)
    db.flush()

    profile = Profile(
        user_id=user.id,
        address=body.address,
        location=body.location,
        city=body.city,
        diet=body.diet,
        allergens=[a.strip().lower() for a in body.allergens if a.strip()],
        budget=body.budget,
    )
    db.add(profile)
    db.commit()

    return EvalTokenResponse(token=create_access_token(user.id))