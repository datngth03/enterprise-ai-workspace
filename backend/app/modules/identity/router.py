from fastapi import APIRouter, HTTPException, Request, status

from app.core.auth import CurrentUser
from app.core.database import SessionDep
from app.core.schemas import IdName
from app.core.security import ACCESS_TOKEN_LIFETIME, AccessLevel, create_access_token
from app.modules.identity import service
from app.modules.identity.models import Role
from app.modules.identity.schemas import LoginRequest, LoginResponse, MeResponse
from app.modules.organization import service as organizations

router = APIRouter(tags=["identity"])


@router.post("/auth/login")
def login(body: LoginRequest, request: Request, session: SessionDep) -> LoginResponse:
    try:
        user_id = service.login(session, body.email, body.password.get_secret_value())
    except service.InvalidCredentialsError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password") from None
    except service.TooManyLoginAttemptsError:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins, try again later"
        ) from None
    secret = request.app.state.settings.jwt_secret.get_secret_value()
    return LoginResponse(
        access_token=create_access_token(user_id, secret),
        expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
    )


@router.get("/me")
def me(context: CurrentUser, session: SessionDep) -> MeResponse:
    user = service.get_user(session, context)
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        organization=IdName.model_validate(organizations.get_organization(session, context)),
        department=IdName.model_validate(organizations.get_own_department(session, context)),
        roles=sorted(Role(row.role) for row in user.roles),
        clearance=AccessLevel(user.clearance),
    )
