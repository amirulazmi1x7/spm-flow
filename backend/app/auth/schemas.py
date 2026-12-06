"""Sign-in contract: the shapes Hazim's real auth/ keeps and Amirul's client uses."""

from datetime import datetime

from pydantic import Field

from app.core.deps import Role
from app.core.schemas import ApiModel

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class RegisterRequest(ApiModel):
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    password: str = Field(min_length=8, max_length=128)
    # "I am a teacher": creates a teacher with approved = false.
    is_teacher: bool = False


class LoginRequest(ApiModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class UserOut(ApiModel):
    id: int
    email: str
    role: Role
    approved: bool  # teachers start false; students and admins are always true


class AdminUserOut(ApiModel):
    """One account as the admin sees it (no password hash, no sessions)."""

    id: int
    email: str
    role: Role
    approved: bool
    created_at: datetime
