from datetime import timedelta

from flask import Blueprint, request, jsonify
from werkzeug.exceptions import Unauthorized, Conflict
from flask_jwt_extended import (
    create_access_token,
    set_access_cookies,
    unset_jwt_cookies,
    jwt_required,
    get_jwt_identity, create_refresh_token, set_refresh_cookies, get_jwt,
    verify_jwt_in_request,
)
from app.entrypoint.routes.common.errors import NotFoundError
from app.dto.auth import (
    AccountDeleteRequest,
    RegisterRequest,
    SignupRequest,
    LoginRequest,
    TokenResponse,
    UserRead
)
from models.common import User as UserModel
from app.entrypoint.routes.auth import auth_blueprint
from app.entrypoint.routes.common.errors import BadRequestError
from app.entrypoint.routes.common.auth import scopes_required
from app.dto.auth import UserUpdate
from app.domains.user.domain import UserDomain
from app.domains.account.domain import AccountDomain
from app.dto.auth import UserListParams

from app.dto.auth import UserPage
from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork

from app.dto.auth import PermissionScope


@auth_blueprint.route("/register", methods=["POST"])
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def register():
    # An unverified company must not be able to provision users. The `auth`
    # blueprint is deliberately outside RESOURCE_SET so that login and /auth/me
    # keep working while unverified, which means the chokepoint's verification
    # gate does not cover this route — it has to say so itself. Without this, an
    # unapproved signup could create unlimited users, which also feeds the
    # per-user billing rate.
    from flask import g
    if not getattr(g, "account_verified", True):
        return jsonify(
            {"msg": "This account is pending verification",
             "code": "account_unverified"}
        ), 403
    payload = RegisterRequest(**request.json)
    # privilege-escalation guard: only the platform owner can create
    # superuser accounts
    if "superuser" in (payload.permission_scope or ""):
        if "superuser" not in get_jwt().get("scopes", []):
            return jsonify({"msg": "Only the platform owner can grant the superuser scope"}), 403
    with SqlAlchemyUnitOfWork() as uow:
        user_read = UserDomain.create_user(uow=uow, payload=payload)
        result = user_read.model_dump(mode="json")
        uow.commit()
    return jsonify(result), 201

@auth_blueprint.route("/permission-catalog", methods=["GET"])
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def permission_catalog():
    """The checklists an admin can grant: menu modules + per-resource CRUD,
    plus each role's preset so the UI can apply a role as a shortcut.

    RESOLVED presets, not the generated baseline. This is load-bearing rather than
    cosmetic: the user editor compares the checklist against the preset and stores
    null when they match, which is what keeps a user FOLLOWING their role. Serving
    the baseline once a role has been overridden would make that comparison miss,
    so picking a role and saving would quietly write an explicit per-user override
    equal to the old defaults — detaching that user from the role without anyone
    choosing to.
    """
    from app.entrypoint.routes.common.permissions import (
        MODULES, RESOURCES, ACTIONS, OWN_ONLY_RESOURCES, resolved_role_presets,
    )
    return jsonify({
        "modules": MODULES,
        "resources": RESOURCES,
        "actions": ACTIONS,
        "own_only_resources": list(OWN_ONLY_RESOURCES),
        "role_presets": resolved_role_presets(),
    }), 200


@auth_blueprint.route("/signup", methods=["POST"])
def signup():
    """Public signup: create a company (account) + its first admin user,
    then sign them in (same token/cookie shape as /auth/login)."""
    payload = SignupRequest(**request.json)
    with SqlAlchemyUnitOfWork(account_uuid=None) as uow:
        user = UserDomain.signup(uow=uow, payload=payload)
        scopes = user.permission_scope.split(",")
        access_token = create_access_token(
            identity=user.uuid,
            additional_claims={"scopes": scopes, "account_uuid": user.account_uuid},
            expires_delta=timedelta(days=1)
        )
        refresh_token = create_refresh_token(
            identity=user.uuid,
            expires_delta=timedelta(days=14)
        )
        uow.commit()
    resp = jsonify(TokenResponse(access_token=access_token,
                                 refresh_token=refresh_token).model_dump(mode="json"))
    set_access_cookies(resp, access_token)
    set_refresh_cookies(resp, refresh_token)
    return resp, 201


@auth_blueprint.route("/login", methods=["POST"])
def login():
    req = LoginRequest(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        user = None
        if req.username_or_email:
            user = uow.user_repository.find_one(username=req.username_or_email, is_deleted=False)
            if not user:
                user = uow.user_repository.find_one(email=req.username_or_email, is_deleted=False)

            if not user or not user.verify_password(req.password):
                raise Unauthorized("Bad credentials")
        elif req.rfid_token:
            user = uow.user_repository.find_one(rfid_token=req.rfid_token, is_deleted=False)
            if not user:
                raise Unauthorized("RFID token not found or invalid")
        else:
            raise BadRequestError("username_or_email or rfid_token must be provided")

        # Deactivated users cannot sign in by ANY credential. Placed after all
        # three lookup branches (username, email, rfid_token) on purpose — put
        # inside one of them and the others would still hand out tokens. A
        # wrong password still reads as "Bad credentials"; only someone who
        # has the right password learns the account is deactivated.
        if not user.is_active:
            raise Unauthorized("This user has been deactivated")

        # deleted and blocked accounts cannot sign in (platform owner exempt)
        if not user.is_superuser:
            account = uow.account_repository.find_one(uuid=user.account_uuid)
            if account and account.is_deleted:
                raise Unauthorized("This account has been deleted")
            if account and account.is_blocked:
                raise Unauthorized("This account is blocked")

        scopes = user.permission_scope.split(",")  # e.g. "read,write,admin"
        access_token = create_access_token(
            identity=user.uuid,
            additional_claims={"scopes": scopes, "account_uuid": user.account_uuid},
            expires_delta=timedelta(days=1)
        )
        # 14-day refresh token
        refresh_token = create_refresh_token(
            identity=user.uuid,
            expires_delta=timedelta(days=14)
        )
        resp = jsonify(TokenResponse(access_token=access_token,
                                     refresh_token=refresh_token).model_dump(mode="json"))
        # also set it as a secure cookie
        set_access_cookies(resp, access_token)
        set_refresh_cookies(resp, refresh_token)
        return resp, 200

@auth_blueprint.route("/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    """Exchange a valid refresh token (header or cookie) for a new access
    token, re-reading the user's scopes so permission changes take effect."""
    current_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        user = uow.user_repository.find_one(uuid=current_uuid, is_deleted=False)
        if not user:
            raise Unauthorized("User not found")
        # a session cannot be renewed once the user is deactivated
        if not user.is_active:
            raise Unauthorized("This user has been deactivated")
        if not user.is_superuser:
            account = uow.account_repository.find_one(uuid=user.account_uuid)
            if account and account.is_deleted:
                raise Unauthorized("This account has been deleted")
            if account and account.is_blocked:
                raise Unauthorized("This account is blocked")
        scopes = user.permission_scope.split(",")
        access_token = create_access_token(
            identity=user.uuid,
            additional_claims={"scopes": scopes, "account_uuid": user.account_uuid},
            expires_delta=timedelta(days=1)
        )
    resp = jsonify({"access_token": access_token})
    set_access_cookies(resp, access_token)
    return resp, 200

@auth_blueprint.route("/account", methods=["DELETE"])
@jwt_required()
def delete_own_account():
    """A company admin deletes their own company (soft delete). On `auth`, not a
    resource blueprint, so a company still awaiting verification can do it too."""
    payload = AccountDeleteRequest(**(request.json or {}))
    with SqlAlchemyUnitOfWork(account_uuid=None) as uow:
        user = uow.user_repository.find_one(uuid=get_jwt_identity(), is_deleted=False)
        if not user:
            raise Unauthorized("User not found")
        AccountDomain.delete_own_account(uow=uow, user=user, password=payload.password)
        uow.commit()
    resp = jsonify({"msg": "Account deleted"})
    unset_jwt_cookies(resp)
    return resp, 200


@auth_blueprint.route("/logout", methods=["POST"])
def logout():
    resp = jsonify({"msg": "Logged out"})
    unset_jwt_cookies(resp)
    return resp, 200

@auth_blueprint.route("/user/<string:user_uuid>", methods=["GET"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def profile(user_uuid: str):
    current_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        user = uow.user_repository.find_one(uuid=user_uuid, is_deleted=False)
        if not user:
            raise NotFoundError("User not found")
        current_user = uow.session.query(UserModel).filter_by(
            uuid=current_uuid, is_deleted=False).one_or_none()
        if not current_user:
            raise NotFoundError("Current user not found")
        if user_uuid != current_uuid and not current_user.is_admin:
            raise BadRequestError("You are not authorized to view this user")
        dto = UserRead.from_orm(user).model_dump(mode="json")
        return jsonify(dto), 200


@auth_blueprint.route("/user/<string:user_uuid>", methods=["PUT"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def update_user(user_uuid: str):
    req = UserUpdate(**request.json)
    current_user_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        user_read = UserDomain.update_user(
            uow=uow,
            user_uuid=user_uuid,
            payload=req,
            current_user_uuid=current_user_uuid,
        )
        dto = user_read.model_dump(mode="json")
        uow.commit()
    return jsonify(dto), 200


@auth_blueprint.route("/users", methods=["GET"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def list_users():
    # validate query-string args
    params = UserListParams(**request.args)

    # build SQLAlchemy filters
    filters = [UserModel.is_deleted == False]
    if params.uuid:
        filters.append(UserModel.uuid == params.uuid)
    if params.first_name:
        filters.append(UserModel.first_name == params.first_name)
    if params.last_name:
        filters.append(UserModel.last_name == params.last_name)
    if params.phone_number:
        filters.append(UserModel.phone_number == params.phone_number)
    if params.username:
        filters.append(UserModel.username == params.username)
    if params.email:
        filters.append(UserModel.email == params.email)
    if params.permission_scope:
        filters.append(UserModel.permission_scope == params.permission_scope.value)
    if params.is_active is not None:
        filters.append(UserModel.is_active == params.is_active)

    with SqlAlchemyUnitOfWork() as uow:
        page_obj = uow.user_repository.find_all_by_filters_paginated(
            filters=filters,
            page=params.page,
            per_page=params.per_page
        )

        # convert each model to a read-DTO
        items = [
            UserRead.from_orm(user).model_dump(mode="json")
            for user in page_obj.items
        ]

        result = UserPage(
            users=items,
            total_count=page_obj.total,
            page=page_obj.page,
            per_page=page_obj.per_page,
            pages=page_obj.pages
        ).model_dump(mode="json")

    return jsonify(result), 200

@auth_blueprint.route("/user/<string:user_uuid>", methods=["DELETE"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def delete_user(user_uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        user_read = UserDomain.delete_user(uow=uow, user_uuid=user_uuid)
        dto = user_read.model_dump(mode="json")
        uow.commit()
    return jsonify(dto), 200

# route to list permission scope enums
@auth_blueprint.route("/permissions", methods=["GET"])
def list_permissions():
    """Roles the caller may assign. Only the platform owner may grant the
    superuser scope, so tenant admins don't see it at all."""
    permissions = [p.value for p in PermissionScope]
    try:
        verify_jwt_in_request(optional=True)
        from flask import g
        caller_scopes = getattr(g, "user_scopes", None) or set(get_jwt().get("scopes", []))
    except Exception:
        caller_scopes = set()
    if PermissionScope.SUPER_ADMIN.value not in caller_scopes:
        permissions = [p for p in permissions if p != PermissionScope.SUPER_ADMIN.value]
    return jsonify(permissions), 200


# me endpoint
@auth_blueprint.route("/me", methods=["GET"])
@jwt_required()
def me():
    from flask import g

    current_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        # self-lookup by verified JWT identity — unscoped so impersonation
        # (superuser row outside the target account) still resolves
        user = uow.session.query(UserModel).filter_by(
            uuid=current_uuid, is_deleted=False).one_or_none()
        if not user:
            raise NotFoundError("User not found")
        dto = UserRead.from_orm(user).model_dump(mode="json")
        # tenant feature cap: the frontend hides non-granted menu modules for
        # every user of the account, admins included (platform owner exempt)
        if not user.is_superuser:
            account = uow.account_repository.find_one(uuid=user.account_uuid)
            dto["account_permissions"] = account.permissions if account else None
            # Both clients render a verification notice instead of the app when
            # this is false. It has to ride on /auth/me because that is the only
            # thing an unverified user can still call — every resource blueprint
            # 403s them, by design.
            dto["account_verified"] = bool(account.is_verified) if account else False
            # so the verification notice can name the company it is about
            dto["account_company_name"] = account.company_name if account else None
        else:
            dto["account_permissions"] = None
            # the platform owner has no tenant to verify
            dto["account_verified"] = True
            dto["account_company_name"] = None
        # impersonation (platform owner operating inside a tenant): tell the
        # frontend which company so it can show a banner + exit control
        imp_account = get_jwt().get("imp_account_uuid")
        if imp_account and user.is_superuser:
            account = uow.account_repository.find_one(uuid=imp_account)
            dto["impersonating_account_uuid"] = imp_account
            dto["impersonating_company"] = account.company_name if account else None
        # the dashboards this user's role may see, resolved server-side. None
        # means all (admin/superuser); a list means exactly these ids, ordered.
        # Both clients render `catalog ∩ this ∩ screens-this-build-ships`, so an
        # id a client does not recognise is simply not drawn. Read from `g` (set
        # at the chokepoint) so it and perms_version agree.
        dto["dashboards"] = getattr(g, "user_dashboards", None)
        # The baseline a client compares later responses against. Read from `g`
        # rather than recomputed here so the body and the X-Perms-Version header
        # can never disagree — computing it twice from two code paths is how a
        # client ends up refreshing in a loop against a version it can never match.
        dto["perms_version"] = getattr(g, "perms_version", None)
        return jsonify(dto), 200


@auth_blueprint.route("/me", methods=["PUT"])
@jwt_required()
def update_me():
    """Self-service update of the caller's own preferences (e.g. preferred
    language). Deliberately separate from the admin-only /user/<uuid> PUT —
    MeUpdate only exposes safe fields."""
    from app.dto.auth import MeUpdate

    req = MeUpdate(**request.json)
    current_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        user = uow.session.query(UserModel).filter_by(
            uuid=current_uuid, is_deleted=False).one_or_none()
        if not user:
            raise NotFoundError("User not found")
        for key, value in req.model_dump(exclude_unset=True).items():
            setattr(user, key, value)
        uow.user_repository.save(model=user, commit=True)
        dto = UserRead.from_orm(user).model_dump(mode="json")
    return jsonify(dto), 200

