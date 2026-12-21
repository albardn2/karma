from enum import Enum

import pydantic
from pydantic import BaseModel, ConfigDict, Field, EmailStr
from typing import Optional, List
from app.dto.utc_datetime import UtcDateTime
from app.entrypoint.routes.common.errors import BadRequestError


class PermissionScope(str, Enum):
    SUPER_ADMIN = "superuser"
    ADMIN = "admin"
    OPERATION_MANAGER = "operation_manager"
    ACCOUNTANT = "accountant"
    OPERATOR = "operator"
    DRIVER = "driver"
    SALES = "sales"
    # Split out of the single SALES role. Both currently carry exactly SALES's
    # grants — see ROLE_ALIASES in scripts/gen_role_presets.py — so the difference
    # between them is a policy decision still to be made, not something the code
    # already encodes.
    SALES_ASSOCIATE = "sales_associate"
    SALES_MANAGER = "sales_manager"
    # أمين مستودع — stock only; see ROLE_OVERRIDES in scripts/gen_role_presets.py
    WAREHOUSE_KEEPER = "warehouse_keeper"
    # Shown as "IT Admin". The value deliberately does not contain "admin": both
    # clients decide admin-ness with scope.includes('admin'), so "it_admin" would
    # have rendered the full admin menu for this role. Grants exactly one thing —
    # the read-only Data Browser (data_browser_access_required, which also admits
    # admin and superuser) — and has no role preset, so on its own it reaches no
    # other resource.
    IT_SUPPORT = "it_support"
    # signs in the facility's attendance kiosk: records card scans and shows
    # today's list, nothing else; see ROLE_OVERRIDES in scripts/gen_role_presets.py
    HR = "hr"

class UserPermissions(BaseModel):
    """Fine-grained ACL for a non-admin user: frontend menu modules plus
    per-resource CRUD grants, validated against the backend registry."""
    model_config = ConfigDict(extra="forbid")
    modules: List[str] = []
    endpoints: dict[str, List[str]] = {}
    # resources limited to the user's own records (OWN_ONLY_RESOURCES)
    own_only: List[str] = []

    @pydantic.model_validator(mode="after")
    def known_keys_only(cls, values):
        from app.entrypoint.routes.common.permissions import (
            MODULE_SET,
            RESOURCE_SET,
            ACTION_SET,
            OWN_ONLY_RESOURCES,
        )
        unknown_own_only = set(values.own_only) - set(OWN_ONLY_RESOURCES)
        if unknown_own_only:
            raise ValueError(f"cannot be limited to own records: {sorted(unknown_own_only)}")
        unknown_modules = set(values.modules) - MODULE_SET
        if unknown_modules:
            raise ValueError(f"unknown modules: {sorted(unknown_modules)}")
        unknown_resources = set(values.endpoints) - RESOURCE_SET
        if unknown_resources:
            raise ValueError(f"unknown resources: {sorted(unknown_resources)}")
        for resource, actions in values.endpoints.items():
            bad = set(actions) - ACTION_SET
            if bad:
                raise ValueError(f"unknown actions for {resource}: {sorted(bad)}")
        return values


def _forbid_admin_permissions(permission_scope: Optional[str], permissions) -> None:
    if permissions is None:
        return
    scopes = set((permission_scope or "").split(","))
    if scopes & {PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value}:
        raise ValueError("admins have full access — permissions apply to non-admin users only")


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    first_name: str
    last_name: str
    password: str
    permission_scope: Optional[str] = PermissionScope.OPERATOR.value
    email: Optional[EmailStr] = None
    phone_number: Optional[str] = None
    language: Optional[str] = None
    rfid_token: Optional[str] = None  # RFID token for user identification
    permissions: Optional[UserPermissions] = None

    @pydantic.model_validator(mode="after")
    def username_not_email(cls, values):
        username = values.username
        # crude check – you can tighten this regex if you like
        if "@" in username:
            raise ValueError("username must not be an email address")
        _forbid_admin_permissions(values.permission_scope, values.permissions)
        return values


class SignupRequest(BaseModel):
    """Public signup: creates a company (account) plus its first admin user."""
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=1, max_length=256)
    username: str
    first_name: str
    last_name: str
    password: str = Field(min_length=6)
    email: Optional[EmailStr] = None
    phone_number: Optional[str] = None
    language: Optional[str] = None

    @pydantic.model_validator(mode="after")
    def username_not_email(cls, values):
        if "@" in values.username:
            raise ValueError("username must not be an email address")
        return values


class AccountDeleteRequest(BaseModel):
    """The caller re-enters their password to delete their company."""
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1)


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    language: Optional[str] = None
    password: Optional[str] = None
    rfid_token: Optional[str] = None  # RFID token for user identification
    # location tracking (admin-managed): the per-user master switch. The publish
    # cadence is global now (LocationTrackingConfig), no longer per-user.
    track_location: Optional[bool] = None
    # deactivation (admin-managed; absent from MeUpdate on purpose, so a
    # deactivated user cannot reactivate themselves)
    is_active: Optional[bool] = None
    # only admins may change this:
    permission_scope: Optional[str] = None
    # fine-grained ACL (admin-managed); explicit null clears it back to
    # legacy role behavior
    permissions: Optional[UserPermissions] = None

class MeUpdate(BaseModel):
    """Self-service profile update — only safe, user-owned preferences."""
    model_config = ConfigDict(extra="forbid")
    language: Optional[str] = None

    @pydantic.field_validator("language")
    def supported_language(cls, v):
        if v is not None and v not in ("en", "ar"):
            from app.entrypoint.routes.common.errors import BadRequestError
            raise BadRequestError("language must be one of: en, ar")
        return v


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username_or_email: Optional[str] = None
    password: Optional[str] = None
    rfid_token: Optional[str] = None

    @pydantic.model_validator(mode="after")
    def check_credentials(cls, values):
        if not values.username_or_email and not values.rfid_token:
            raise BadRequestError("Either username_or_email or rfid_token must be provided")
        if values.username_or_email and values.rfid_token:
            raise BadRequestError("Only one of username_or_email or rfid_token should be provided")
        return values


class TokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_token: str
    refresh_token: str

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    uuid: str
    username: str
    first_name: str
    last_name: str
    email: Optional[str]
    phone_number: Optional[str]
    language: Optional[str]
    track_location: bool = False
    created_at: UtcDateTime
    permission_scope: Optional[str]
    is_deleted: bool
    # False = deactivated: cannot sign in and live sessions are cut
    is_active: bool = True
    account_uuid: Optional[str] = None
    # explicit per-user override (None = follow the role preset)
    permissions: Optional[dict] = None
    # what actually governs the user: explicit override or role preset
    # (None for admins = full access). Frontends filter menus on this.
    effective_permissions: Optional[dict] = None
    # True when `permissions` really differs from the role's defaults; the app
    # then builds the menu from the checklist instead of the role's short menu
    has_custom_permissions: bool = False

    @pydantic.model_validator(mode="after")
    def resolve_effective(cls, values):
        from app.entrypoint.routes.common.permissions import differs_from_role, preset_for_scope
        scopes = set((values.permission_scope or "").split(","))
        if scopes & {"admin", "superuser"}:
            values.effective_permissions = None
        elif values.permissions:
            values.effective_permissions = values.permissions
            values.has_custom_permissions = differs_from_role(
                values.permissions, values.permission_scope
            )
        else:
            values.effective_permissions = preset_for_scope(values.permission_scope)
        return values


class UserListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Optional[str] = None
    email: Optional[str] = None
    permission_scope: Optional[PermissionScope] = None
    phone_number: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    uuid: Optional[str] = None
    is_active: Optional[bool] = None
    page: int = Field(1, gt=0)
    per_page: int = Field(20, gt=0, le=100)

class UserPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    users: List[UserRead]
    total_count: int
    page: int
    per_page: int
    pages: int


