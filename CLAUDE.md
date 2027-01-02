# CLAUDE.md

## Project overview
KARMA ERP is a multi-tenant operations ERP for distribution businesses: customers, sales orders, invoices,
payments, purchasing, inventory, trips/route distribution with live driver location, expenses and simple
dashboards. Each tenant is an `account` (a company). There is no core accounting module (no general ledger or
chart of accounts) yet; money is tracked through financial accounts, transactions, payments and payouts.
Clients: a React web app (`frontend/`) and an Expo mobile app (`expo_app/`), both in English and Arabic (RTL).
The public company website (karma-grp.com) lives in `website/`: a separate static-site service with its own
server and workflows (`website-*.yml`), not part of the ERP. See `website/README.md`.

## Tech stack
- **API** (`backend/`): Python 3.10 in Docker (`python:3.10`, local venv is 3.12), Flask 3.1, SQLAlchemy +
  GeoAlchemy2, Pydantic 2.11.3 DTOs, flask-jwt-extended (JWT in the `Authorization` header), gunicorn.
- **DB**: PostgreSQL 13 + PostGIS 3.1 (`postgis/postgis:13-3.1-alpine`), migrations with Alembic.
- **Deps**: Poetry (`backend/pyproject.toml` + `poetry.lock`). Not uv, not requirements.txt.
- **Assistant** (`backend/assistant/`): separate Python 3.12 service (Starlette/uvicorn, Anthropic SDK),
  own `requirements.txt` and Dockerfile, port 5077.
- **Web** (`frontend/`): React 18 + Vite + TypeScript, wouter routing, TanStack Query, Tailwind + Radix (shadcn),
  served in dev by an Express wrapper (`server/index.ts`). npm.
- **Mobile** (`expo_app/`): Expo SDK 54, React Native 0.81, React 19, expo-router. npm. Built on EAS.
- **Tests**: pytest (API, assistant), Jest via `jest-expo` (mobile). No web tests.

## Commands
Run from the repo root unless noted. The local stack is Docker Compose.
```sh
# full stack (db, migrate, seed, api :5000, assistant :5077, web :3000); login admin / admin
docker compose -f docker-compose.local.yml up --build -d
docker compose -f docker-compose.local.yml up --build -d frontend   # website only, no assistant
docker compose -f docker-compose.local.yml logs -f backend
docker compose -f docker-compose.local.yml down        # keeps data (volume karma_pg_data)
docker compose -f docker-compose.local.yml down -v     # DELETES the local database

# API tests: run inside the container (Python 3.10 + locked deps). Pass `tests`, see Gotchas.
docker exec -w /karma karma-backend-1 python -m pytest tests -q
docker exec -w /karma karma-backend-1 python -m pytest tests/domains/test_role_presets.py -q
docker exec -w /karma karma-backend-1 python -m pytest "tests/domains/test_role_presets.py::test_with_no_overrides_every_role_is_the_generated_baseline"

# assistant tests (needs its own image)
docker compose -f docker-compose.local.yml run --rm --no-deps -T assistant python -m pytest assistant/tests -q

# migrations (backend/ is mounted, so new files land in the repo)
docker compose -f docker-compose.local.yml exec backend alembic upgrade head
docker compose -f docker-compose.local.yml exec backend alembic heads      # must print exactly one head
docker compose -f docker-compose.local.yml exec backend alembic revision --autogenerate -m "add x to y"
# seed the admin user (idempotent)
docker compose -f docker-compose.local.yml exec -e PYTHONPATH=/karma backend python scripts/seed_admin.py

# web (in frontend/)
npm install
npm run check     # tsc type check
npm run build     # vite build + esbuild server bundle into dist/
# mobile (in expo_app/)
npm install
npx expo start
npx expo lint
npx jest --ci     # `npm test` runs jest --watchAll and never exits
```
Lint/format: no Python linter or formatter is configured, and the web app has no ESLint or Prettier.
Only `expo_app` has a linter (`npx expo lint`). TODO: confirm whether a formatter is wanted.

## Architecture
```
backend/
  app/__init__.py        app factory, blueprint registration, the per-request auth/tenant chokepoint
  app/entrypoint/routes/<resource>/   Flask blueprints (routes.py + __init__.py); common/ = auth, errors, permissions
  app/domains/<resource>/domain.py    business logic as static methods on <Resource>Domain
  app/dto/<resource>.py               Pydantic request/response models (Create/Update/Read/ListParams/Page)
  app/adapters/repositories/          one repository per model, tenant-scoped (AbstractRepository)
  app/adapters/unit_of_work/          SqlAlchemyUnitOfWork: session + every repository, scoped to g.account_uuid
  models/common.py                    ALL SQLAlchemy models in one file
  migrations/versions/                Alembic revisions
  assistant/  location_ingest/  daily_tasks/   separate services (AI assistant, MQTT location ingest, cron jobs)
frontend/client/src/   pages/ (one file per screen), components/<area>/, contexts/AuthContext.tsx,
                       lib/queryClient.ts (apiRequest), lib/config.ts (API URL), i18n/translations/<area>.ts
expo_app/              app/ (expo-router file routes), components/, contexts/, i18n/translations.ts
```
**Request flow:** UI → `apiRequest` / react-query → Flask blueprint → `_load_request_identity` (`app/__init__.py`)
loads the user fresh from the DB and sets `g.account_uuid`, `g.user_acl`, `g.is_admin` and enforces the per-endpoint
ACL → route decorators `@jwt_required()` + `@scopes_required(...)` → route builds a DTO → `with SqlAlchemyUnitOfWork() as uow:`
→ `<Resource>Domain` method → repository (auto-filters by `account_uuid`) → Postgres → `<Read>.from_orm(...).model_dump(mode="json")`.

**Main entities** (all in `models/common.py`, all carry `account_uuid`):
- Sales: `Customer` → `CustomerOrder` → `CustomerOrderItem` (→ `Material`) → `Invoice` → `InvoiceItem`; `Payment` → `Invoice`.
- Purchasing: `Vendor` → `PurchaseOrder` → `PurchaseOrderItem` (→ `Material`); `Payout` → purchase order / expense / employee.
- Adjustments: `CreditNoteItem` / `DebitNoteItem` → invoice item or purchase order item.
- Stock: `Inventory` (material × warehouse) ← `InventoryEvent` (from PO items, order items, processes, notes).
- Distribution: `Workflow` → `WorkflowExecution` → `Trip` (vehicle, warehouse) → `TripStop` (customer);
  orders and payments can hang off a trip stop; `VehicleInventory` / `VehicleInventoryEvent` track van stock.
- Money: `FinancialAccount`, `Transaction`, `Expense`, `ExchangeRate`. Platform: `Account`, `User`, `AccountLedgerEntry` (billing).

## Conventions
- New API resource: blueprint in `app/entrypoint/routes/<name>/__init__.py` (`Blueprint('<name>', __name__)` then
  `from . import routes`), register it in `create_app` with a kebab-case `url_prefix` (`/purchase-order`),
  DTOs in `app/dto/<name>.py`, logic in `app/domains/<name>/domain.py`, repository + UoW attribute.
- Routes: `POST /`, `GET /`, `GET /<uuid>`, `PUT /<uuid>`, `DELETE /<uuid>`. Lists are paginated (`page`, `per_page`).
- Primary keys are `uuid` strings (`String(36)`). Deletes are soft: set `is_deleted = True`, and always filter
  `is_deleted=False` on reads.
- Errors: raise `BadRequestError` / `NotFoundError` (or `ApiError(msg, status_code)`) from
  `app/entrypoint/routes/common/errors.py`. They render as `{"error": ...}`. Pydantic errors become 422.
- Domain methods take `uow` first and do not commit. The route owns `uow.commit()`.
- Raw `uow.session.query(...)` bypasses tenant scoping: add `Model.account_uuid == uow.account_uuid` yourself.
- Comments explain *why* (incidents, measured numbers). Keep that style; don't strip existing comments.
- Web page: add `pages/<Name>.tsx`, a `<Route ... component={() => <ProtectedRoute>...}>` in `App.tsx`, a nav entry
  in `components/layout/Sidebar.tsx` (and `MobileBottomNav.tsx` if needed), and strings in both `en` and `ar` of
  `i18n/translations/<area>.ts`. A nav item's module id is `href.slice(1)` and must exist in backend `MODULES`.
- Every user-facing string goes through `t()` in both clients. Arabic is Modern Standard Arabic. Layouts must work RTL.
- Branches: `feat/…`, `fix/…`, `chore/…`, `docs/…`. Open PRs to `main`; CODEOWNERS requires @albardn2's review.
- Known, deliberately skipped gaps go in `DEFERRED.md` with file links, not in code TODOs.

## Auth & roles
- Login `POST /auth/login` with `{"username_or_email", "password"}` → JWT (24h). `User.permission_scope` is a
  comma-separated role list. Roles: `PermissionScope` in `app/dto/auth.py` (`superuser`, `admin`,
  `operation_manager`, `accountant`, `operator`, `driver`, `sales`, `sales_associate`, `sales_manager`, `warehouse_keeper`,
  `it_support`).
- `it_support` ("IT Admin") grants only the read-only Data Browser (`/data-browser`, gated by
  `data_browser_access_required` in `common/auth.py`, which also admits `admin` and `superuser`). It has no preset,
  so it reaches nothing else. Never give a role a
  value containing `admin` or `superuser`: many client checks use `scope.includes('admin')`.
- `superuser` = platform owner (cross-tenant, `/super-admin`, can impersonate). `admin` = tenant admin. Both bypass the ACL.
- Everyone else gets fine-grained CRUD per blueprint: their own checklist or the role preset from
  `app/entrypoint/routes/common/role_presets.json` (baseline, overridable from Super Admin). Enforced in
  `_load_request_identity`. The account's feature cap and verification also apply.
- `@scopes_required(PermissionScope.SUPER_ADMIN.value)` alone = superuser only. Admin-only routes stay admin-only.
- New resource blueprint: add it to `RESOURCES` (and the menu id to `MODULES`) in `common/permissions.py`, then
  regenerate presets with `docker exec karma-backend-1 python scripts/gen_role_presets.py` and paste into
  `role_presets.json`. A POST that only reads belongs in `READ_SHAPED_POST_ENDPOINTS`.

## Database rules
- Every schema change is an Alembic migration in `backend/migrations/versions/` that matches `models/common.py`.
- Never edit or delete a migration that is on `main`. Add a new one.
- Autogenerate, then read and fix the file. Write a real `downgrade()`. Keep one head (`alembic heads`).
- Name constraints and indexes explicitly (`ix_<table>_<col>`, `uq_<table>_<cols>`). New tenant tables need
  `account_uuid` with an FK to `account.uuid` and an index.
- Backfills or `NOT NULL` on existing tables: handle existing rows in the migration itself.
- Merging to `main` runs `alembic upgrade head` against **production** automatically.

## Rules for Claude
- Run the relevant tests (and `npm run check` / `npx expo lint` for client changes) before saying a task is done.
  Report failures with output. Compare against the known pre-existing failures below rather than hiding them.
- Don't add dependencies (Poetry, npm, assistant requirements) without asking.
- Keep changes small and focused on the task. No drive-by refactors or reformatting.
- Never commit secrets, `.env` files, tokens or credentials.
- Ask before destructive DB operations: `down -v`, `alembic downgrade`, `DROP`/`TRUNCATE`/mass `UPDATE`/`DELETE`, or anything against a non-local DB.
- Don't push to or merge into `main` (it deploys to production). Work on a branch and let the user open or merge the PR.
- Every query must stay tenant-scoped. Treat a missing `account_uuid` filter as a security bug.
- Backend changes that affect a screen usually need both clients updated (web and Expo).

## Gotchas
- `pytest` without a path also collects `backend/assistant/tests`, which fail on import (`httpx`) in the API image.
  Always pass `tests`.
- Pre-existing failures (as of 2026-11-28): `pytest tests` → 1119 passed, 224 failed. Almost all are
  `tests/entrypoint/routes/test_*.py` (2025-era) returning 401, because their tokens name users that don't
  exist and the chokepoint now rejects those. Plus 5 in `test_transaction_domain.py` (stale DTO fields) and a
  flaky `test_lot_id_generation.py`. There is no CI test job, so nothing catches regressions automatically.
- `npm run check` in `frontend/` fails today with 61 errors across ~26 files, `server/` and many `client/src` pages
  included. Compare against a clean checkout rather than expecting zero. `npx expo lint` has 2 errors in
  `app/assistant.tsx`, and `expo_app` tsc has 9 (7 in test typings).
- `frontend/server/` and `shared/schema.ts` (drizzle, passport, sessions) are leftover scaffolding. The real API
  is Flask, so don't add server logic there.
- macOS AirPlay Receiver holds port 5000. Turn it off, or the API container can't bind.
- The API container mounts `./backend`, so code reloads, but dependency changes need `--build`.
- `JWT_SECRET_KEY` is required or the app refuses to boot. The local compose sets a dev value.
- Prod sets `PG_SESSION_OPTIONS` (statement_timeout 30s etc.) for the web service only. Locally there are no timeouts,
  so slow queries don't show up here.
- Unset `MQTT_BROKER_HOST` falls back to the **public** `broker.emqx.io`, and `OSRM_BASE_URL` to the public OSRM demo.
- Money columns are floats. Compare with `MONEY_TOLERANCE` (`models/common.py`), never `== 0`.
- Branches share the local DB volume. A branch migration breaks `main`'s migrate step until you downgrade or reset.
- Mobile builds only run on a commit message starting with `[build_apps]` / `[build_apps:ios|android]` or on manual dispatch.
- The assistant needs `ANTHROPIC_API_KEY` in a root `.env`, and it is off per company until enabled in Super Admin → Assistant.
