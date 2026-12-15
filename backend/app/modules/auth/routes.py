from fastapi import APIRouter, Depends, HTTPException, status

from app.core.middleware import require_auth
from app.modules.auth.schemas import (
    TokenResponse,
    UserLoginRequest,
    UserMeResponse,
    UserRegisterRequest,
    UserResponse,
)
from app.modules.auth.service import auth_service

router = APIRouter(tags=["Auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: UserRegisterRequest):
    """Create a new user with a hashed password and issue a JWT access token."""
    try:
        user = auth_service.register_user(payload)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        ) from e

    return TokenResponse(
        access_token=auth_service.create_access_token(user.id),
        token_type="bearer",
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: UserLoginRequest):
    """Verify credentials and issue a JWT access token."""
    try:
        token = auth_service.authenticate(payload)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
        ) from e

    return TokenResponse(access_token=token, token_type="bearer")


@router.get("/me", response_model=UserMeResponse)
async def me(user_id: str = Depends(require_auth)):
    """Return the currently authenticated user's information."""
    try:
        user = auth_service.get_user_by_id(user_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e

    return UserMeResponse(user=user)


@router.post("/logout")
async def logout():
    """Stateless logout for JWT-based authentication.

    Since JWTs are stateless, this endpoint only serves as a semantic endpoint.
    The client is responsible for deleting the token from storage.
    There is no server-side session to invalidate.
    """
    return {"message": "Logged out successfully"}
