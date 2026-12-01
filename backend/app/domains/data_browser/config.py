"""The ONE place to change what the Data Browser exposes.

The Data Browser is a read-only, SE16-style table viewer for users holding the
`it_support` ("IT Admin"), `admin` or `superuser` role. It only ever shows tables named in TABLES below,
always filtered to the caller's own company (account_uuid), and never shows a
column matched by GLOBAL_EXCLUDED_COLUMN_PATTERNS or a table's exclude_columns.

To expose a table: add it to TABLES. It must be an ORM table in models/common.py
that carries account_uuid — schema.py refuses to start otherwise, because a table
without that column cannot be scoped to one company.

To hide a column: add it to that table's exclude_columns (or, for a name that is
sensitive wherever it appears, to GLOBAL_EXCLUDED_COLUMN_PATTERNS). Hidden columns
are removed outright, not masked: they are absent from the column list, cannot be
filtered or sorted on, and never come back in a row.
"""

# Column names that are never exposed on any table (case-insensitive regex search).
GLOBAL_EXCLUDED_COLUMN_PATTERNS = [
    r"password",
    r"token",
    r"secret",
    r"api_?key",
    r"hash",
]

# table name -> {"label": friendly name, "exclude_columns": [extra hidden columns]}
TABLES = {
    # sales
    "customer": {"label": "Customers"},
    "customer_tag_event": {"label": "Customer Tag Events"},
    "customer_order": {"label": "Customer Orders"},
    "customer_order_item": {"label": "Customer Order Items"},
    "invoice": {"label": "Invoices"},
    "invoice_item": {"label": "Invoice Items"},
    "payment": {"label": "Payments"},
    "credit_note_item": {"label": "Credit Note Items"},
    "debit_note_item": {"label": "Debit Note Items"},
    # purchasing
    "vendor": {"label": "Vendors"},
    "purchase_order": {"label": "Purchase Orders"},
    "purchase_order_item": {"label": "Purchase Order Items"},
    "payout": {"label": "Payouts"},
    # products and stock
    "material": {"label": "Materials (Products)"},
    "pricing": {"label": "Pricing"},
    "warehouse": {"label": "Warehouses"},
    "inventory": {"label": "Inventory"},
    "inventory_event": {"label": "Inventory Events"},
    "process": {"label": "Processes"},
    "process_template": {"label": "Process Templates"},
    "quality_control": {"label": "Quality Control"},
    "fixed_asset": {"label": "Fixed Assets"},
    # money
    "financial_account": {"label": "Financial Accounts"},
    "transaction": {"label": "Transactions"},
    "expense": {"label": "Expenses"},
    "exchange_rate": {"label": "Exchange Rates"},
    # people
    "employee": {"label": "Employees"},
    # rfid_token and password are already caught by the global patterns;
    # `permissions` is the user's access checklist, which is not operational data
    "user": {"label": "Users", "exclude_columns": ["permissions"]},
    # distribution
    "vehicle": {"label": "Vehicles"},
    "vehicle_inventory": {"label": "Vehicle Inventory"},
    "vehicle_inventory_event": {"label": "Vehicle Inventory Events"},
    "service_area": {"label": "Service Areas"},
    "routing_strategy": {"label": "Routing Strategies"},
    "workflow_execution": {"label": "Workflow Executions"},
    "task_execution": {"label": "Task Executions"},
    "trip": {"label": "Trips"},
    "trip_stop": {"label": "Trip Stops"},
    "location_ping": {"label": "Location Pings"},
}

# Deliberately NOT in TABLES (kept here so nobody re-adds them by accident):
#   account, platform_setting, task, workflow — no account_uuid: platform-wide or
#       shared rows that cannot be scoped to one company
#   account_ledger_entry — the platform's billing ledger for the tenant
#   idempotency_record — stores raw API response bodies
#   assistant_conversation, assistant_usage, assistant_action,
#   assistant_account_setting, assistant_plan_change — chat content and billing
#   location_tracking_config — settings, not operational data
#   data_browser_audit_log — the Data Browser's own audit trail
#   alembic_version, spatial_ref_sys and the PostGIS/tiger tables — not ORM tables,
#       so they could not be listed even if named here

# Page sizes the UI offers, the default, and the hard server-side cap on rows per
# request. MAX_ROWS is enforced by the server whatever the client sends.
PAGE_SIZES = [50, 200, 500, 1000]
DEFAULT_PER_PAGE = 200
MAX_ROWS = 5000

# Postgres timeouts for Data Browser queries (milliseconds). The record query and
# its count share STATEMENT_TIMEOUT_MS; each table-list row count gets the shorter
# COUNT_TIMEOUT_MS so one huge table cannot hold the whole list up.
STATEMENT_TIMEOUT_MS = 10000
COUNT_TIMEOUT_MS = 3000
LOCK_TIMEOUT_MS = 2000

# Request limits
MAX_FILTERS = 20
MAX_SORTS = 5
MAX_IN_VALUES = 200
