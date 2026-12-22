from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.auth.security import create_access_token, hash_password, verify_password
from app.db.models import Profile, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["auth"])

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: float = 500.0
    address: str = ""
    location: str = "12.9716,77.5946"
    city: str = "Bengaluru"


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ProfileUpdateRequest(BaseModel):
    address: str | None = None
    location: str | None = None
    city: str | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: float | None = None


class ProfileResponse(BaseModel):
    user_id: int
    email: str
    address: str
    location: str
    city: str
    diet: str
    allergens: list[str]
    budget: float


@router.post("/auth/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(email=email, password_hash=hash_password(body.password))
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

    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    return TokenResponse(access_token=create_access_token(user.id))


@router.get("/profile", response_model=ProfileResponse)
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        address=profile.address,
        location=profile.location,
        city=profile.city,
        diet=profile.diet,
        allergens=profile.allergens or [],
        budget=profile.budget,
    )


@router.put("/profile", response_model=ProfileResponse)
def update_profile(
    body: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    if body.address is not None:
        profile.address = body.address
    if body.location is not None:
        profile.location = body.location
    if body.city is not None:
        profile.city = body.city
    if body.diet is not None:
        profile.diet = body.diet
    if body.allergens is not None:
        profile.allergens = [a.strip().lower() for a in body.allergens if a.strip()]
    if body.budget is not None:
        profile.budget = body.budget

    db.commit()
    db.refresh(profile)

    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        address=profile.address,
        location=profile.location,
        city=profile.city,
        diet=profile.diet,
        allergens=profile.allergens or [],
        budget=profile.budget,
    )