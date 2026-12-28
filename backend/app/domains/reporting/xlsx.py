"""Render a report payload (see reports.py) as an .xlsx workbook.

Real numbers in the cells, not formatted strings, so the reader can sum, filter
and pivot in Excel. Arabic exports flip the sheet right-to-left.
"""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

TITLES = {
    "aging-receivables": {"en": "Aging Receivables", "ar": "أعمار الذمم المدينة"},
    "customer-balances": {"en": "Customer Balance Summary", "ar": "ملخص أرصدة العملاء"},
    "open-receivables": {"en": "Open Receivables Detail", "ar": "تفاصيل الذمم المدينة المفتوحة"},
    "sales-summary": {"en": "Sales Summary", "ar": "ملخص المبيعات"},
    "sku-cost-margin": {"en": "SKU Cost and Margin", "ar": "تكلفة وهامش المنتجات"},
    "balance-sheet": {"en": "Balance Sheet", "ar": "الميزانية العمومية"},
    "income-statement": {"en": "Income Statement", "ar": "قائمة الدخل"},
}

_FILTER_LABELS = {
    "as_of": {"en": "As of", "ar": "حتى تاريخ"},
    "from": {"en": "From", "ar": "من"},
    "to": {"en": "To", "ar": "إلى"},
    "customer": {"en": "Customer", "ar": "العميل"},
    "category": {"en": "Category", "ar": "الفئة"},
    "material_type": {"en": "Material type", "ar": "نوع المادة"},
    "group_by": {"en": "Grouped by", "ar": "التجميع حسب"},
    "min_days": {"en": "Min. days outstanding", "ar": "الحد الأدنى لأيام الاستحقاق"},
    "currency": {"en": "Reporting currency", "ar": "عملة التقرير"},
    "generated": {"en": "Generated", "ar": "تاريخ الإنشاء"},
    "unconverted": {
        "en": "Items left out (no exchange rate)",
        "ar": "بنود مستبعدة (لا يوجد سعر صرف)",
    },
}
_TOTAL = {"en": "Total", "ar": "الإجمالي"}

_GROUP_BY_LABELS = {
    "material": {"en": "Material", "ar": "المادة"},
    "category": {"en": "Customer category", "ar": "فئة العميل"},
    "category_material": {"en": "Customer category and material", "ar": "فئة العميل والمادة"},
}

_FORMATS = {
    "money": "#,##0.00;[Red]-#,##0.00",
    "number": "#,##0.###",
    "int": "0",
    "pct": '0.0"%"',
    "date": "yyyy-mm-dd",
}

_HEADER_FILL = PatternFill("solid", fgColor="1E3A5F")
_TOTAL_FILL = PatternFill("solid", fgColor="E8EDF4")
_THIN = Side(style="thin", color="C9D3E0")


def _category_label(value, lang: str):
    if not value:
        return None
    from app.domains.reporting.reports import category_label  # reports imports nothing from here
    return category_label(value)[lang]


def _cell_value(col: dict, raw, lang: str):
    if raw is None:
        return None
    if isinstance(raw, dict) and lang in raw:  # localized label, e.g. kind_label
        return raw[lang]
    if col["kind"] == "date" and isinstance(raw, str):
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return raw
    return raw


def _append(ws, values: list) -> None:
    """Append a row whose text stays text. Names and notes are typed by users,
    and openpyxl stores any string starting with "=" as a formula, so a customer
    called "=HYPERLINK(...)" would run when the file is opened. It also refuses
    control characters, which would fail the whole export."""
    ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in values])
    for cell in ws[ws.max_row]:
        if cell.data_type == "f":
            cell.data_type = "s"


def _append_totals(ws, cols: list, totals: dict, lang: str) -> int:
    """Append the bold totals row and return its row number."""
    total_vals = []
    for i, c in enumerate(cols):
        if i == 0:
            total_vals.append(_TOTAL[lang])
        elif c["kind"] in ("money", "int", "pct") and isinstance(totals.get(c["key"]), (int, float)):
            total_vals.append(totals[c["key"]])
        else:
            total_vals.append(None)
    ws.append(total_vals)
    tr = ws.max_row
    for i, c in enumerate(cols, start=1):
        cell = ws.cell(row=tr, column=i)
        cell.font = Font(bold=True)
        cell.fill = _TOTAL_FILL
        cell.border = Border(top=_THIN)
        fmt = _FORMATS.get(c["kind"])
        if fmt:
            cell.number_format = fmt
    return tr


def render(payload: dict, *, lang: str = "en", customer_name: str | None = None) -> bytes:
    lang = "ar" if lang == "ar" else "en"
    cols = payload["columns"]
    title = TITLES.get(payload["report"], {}).get(lang, payload["report"])

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.sheet_view.rightToLeft = lang == "ar"

    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)

    f = payload.get("filters", {})
    meta = [
        ("as_of", f.get("as_of")),
        ("from", f.get("from")),
        ("to", f.get("to")),
        ("customer", customer_name),
        ("category", _category_label(f.get("category"), lang)),
        ("material_type", f.get("material_type")),
        ("min_days", f.get("min_days") or None),
        ("group_by", _GROUP_BY_LABELS.get(f.get("group_by"), {}).get(lang)),
        ("currency", payload.get("target_currency")),
        ("generated", datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")),
    ]
    for key, val in meta:
        if val not in (None, ""):
            _append(ws, [_FILTER_LABELS[key][lang], val])
    unconv = payload.get("unconverted") or {}
    if unconv.get("count"):
        detail = ", ".join(f"{v:,.2f} {k}" for k, v in unconv["by_currency"].items())
        ws.append([_FILTER_LABELS["unconverted"][lang], f"{unconv['count']} ({detail})"])
    ws.append([])

    header_row = ws.max_row + 1
    ws.append([c["label"][lang] for c in cols])
    for i in range(1, len(cols) + 1):
        cell = ws.cell(row=header_row, column=i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row in payload["rows"]:
        _append(ws, [_cell_value(c, row.get(c["key"]), lang) for c in cols])
        r = ws.max_row
        for i, c in enumerate(cols, start=1):
            fmt = _FORMATS.get(c["kind"])
            if fmt:
                ws.cell(row=r, column=i).number_format = fmt

    totals = payload.get("totals") or {}
    if not totals:
        # a report whose rows do not add up (per-SKU costs) has no totals row
        tr = ws.max_row + 1
    else:
        tr = _append_totals(ws, cols, totals, lang)

    for i, c in enumerate(cols, start=1):
        longest = max(
            [len(str(c["label"][lang]))]
            + [len(str(_cell_value(c, row.get(c["key"]), lang) or "")) for row in payload["rows"][:500]]
        )
        ws.column_dimensions[get_column_letter(i)].width = min(max(10, longest + 2), 45)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(cols))}{tr - 1}"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
