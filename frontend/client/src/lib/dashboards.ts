import {
  LayoutDashboard,
  Landmark,
  BarChart3,
  TrendingUp,
  Receipt,
  ClipboardList,
  Package,
  UserPlus,
  MapPin,
  Filter,
  Hourglass,
  Users,
  FileText,
  ShoppingCart,
  Calculator,
  Scale,
  type LucideIcon,
} from "lucide-react";

export interface DashboardEntry {
  /** shared id — matches permissions.py DASHBOARD_CATALOG and the app registry */
  id: string;
  href: string;
  icon: LucideIcon;
  titleKey: string;
  descKey: string;
}

/**
 * Dashboards actually implemented in the web client, in catalog order.
 *
 * The backend DASHBOARD_CATALOG lists six ids; these are the two that have a screen
 * today (business-overview is the existing overview at "/"). The hub renders the
 * INTERSECTION of this list with the role's assignment, so a role granted an id we
 * have not built yet simply shows nothing for it rather than a dead link — and a new
 * dashboard becomes visible the moment its entry is added here.
 */
export const IMPLEMENTED_DASHBOARDS: DashboardEntry[] = [
  {
    // "/" is now Home (the stacked feed); the overview keeps its own page here
    id: "business-overview",
    href: "/dashboards/business-overview",
    icon: LayoutDashboard,
    titleKey: "dashboards.businessOverview",
    descKey: "dashboards.businessOverviewDesc",
  },
  {
    id: "profitability",
    href: "/dashboards/profitability",
    icon: BarChart3,
    titleKey: "dashboards.profitability",
    descKey: "dashboards.profitabilityDesc",
  },
  {
    // sits next to profitability: same cost-bearing grants, and a reader
    // comparing margin by period against margin by material wants both
    id: "material-profitability",
    href: "/dashboards/material-profitability",
    icon: BarChart3,
    titleKey: "dashboards.materialProfitability",
    descKey: "dashboards.materialProfitabilityDesc",
  },
  {
    id: "revenue-over-time",
    href: "/dashboards/revenue-over-time",
    icon: TrendingUp,
    titleKey: "dashboards.revenueOverTime",
    descKey: "dashboards.revenueOverTimeDesc",
  },
  {
    id: "customer-orders",
    href: "/dashboards/customer-orders",
    icon: ClipboardList,
    titleKey: "dashboards.customerOrders",
    descKey: "dashboards.customerOrdersDesc",
  },
  {
    id: "new-customers",
    href: "/dashboards/new-customers",
    icon: UserPlus,
    titleKey: "dashboards.newCustomers",
    descKey: "dashboards.newCustomersDesc",
  },
  {
    id: "materials-sold",
    href: "/dashboards/materials-sold",
    icon: Package,
    titleKey: "dashboards.materialsSold",
    descKey: "dashboards.materialsSoldDesc",
  },
  {
    id: "trip-stops",
    href: "/dashboards/trip-stops",
    icon: MapPin,
    titleKey: "dashboards.tripStops",
    descKey: "dashboards.tripStopsDesc",
  },
  // the personal set — the same charts filtered to the signed-in user's own
  // records, backed by self-scoped endpoints
  {
    id: "my-revenue",
    href: "/dashboards/my-revenue",
    icon: TrendingUp,
    titleKey: "dashboards.myRevenue",
    descKey: "dashboards.myRevenueDesc",
  },
  {
    id: "my-materials-sold",
    href: "/dashboards/my-materials-sold",
    icon: Package,
    titleKey: "dashboards.myMaterialsSold",
    descKey: "dashboards.myMaterialsSoldDesc",
  },
  {
    id: "my-new-customers",
    href: "/dashboards/my-new-customers",
    icon: UserPlus,
    titleKey: "dashboards.myNewCustomers",
    descKey: "dashboards.myNewCustomersDesc",
  },
  {
    id: "my-trip-stops",
    href: "/dashboards/my-trip-stops",
    icon: MapPin,
    titleKey: "dashboards.myTripStops",
    descKey: "dashboards.myTripStopsDesc",
  },
  {
    id: "spend",
    href: "/dashboards/spend",
    icon: Receipt,
    titleKey: "dashboards.spend",
    descKey: "dashboards.spendDesc",
  },
  {
    id: "tag-funnels",
    href: "/dashboards/tag-funnels",
    icon: Filter,
    titleKey: "dashboards.tagFunnels",
    descKey: "dashboards.tagFunnelsDesc",
  },
];

/**
 * Which dashboards to show a user.
 *
 * `null`/absent assignment means unrestricted — admins and the platform owner carry
 * no dashboard list and must see everything, the same null-means-allow rule the
 * module and endpoint gates use. A list means exactly those ids.
 */
export function visibleDashboards(
  assigned: string[] | null | undefined,
): DashboardEntry[] {
  if (!assigned) return IMPLEMENTED_DASHBOARDS;
  const set = new Set(assigned);
  return IMPLEMENTED_DASHBOARDS.filter((d) => set.has(d.id));
}

/**
 * Reporting & Analytics: tabular reports with filters and Excel/PDF export, all
 * rendered by pages/Report.tsx. Same ids as permissions.py DASHBOARD_CATALOG, so
 * the role assignment decides who sees each one (and the API enforces it).
 */
export const IMPLEMENTED_REPORTS: DashboardEntry[] = [
  {
    id: "aging-receivables",
    href: "/dashboards/reports/aging-receivables",
    icon: Hourglass,
    titleKey: "reports.agingReceivables",
    descKey: "reports.agingReceivablesDesc",
  },
  {
    id: "customer-balances",
    href: "/dashboards/reports/customer-balances",
    icon: Users,
    titleKey: "reports.customerBalances",
    descKey: "reports.customerBalancesDesc",
  },
  {
    id: "open-receivables",
    href: "/dashboards/reports/open-receivables",
    icon: FileText,
    titleKey: "reports.openReceivables",
    descKey: "reports.openReceivablesDesc",
  },
  {
    id: "sales-summary",
    href: "/dashboards/reports/sales-summary",
    icon: ShoppingCart,
    titleKey: "reports.salesSummary",
    descKey: "reports.salesSummaryDesc",
  },
  {
    id: "sku-cost-margin",
    href: "/dashboards/reports/sku-cost-margin",
    icon: Calculator,
    titleKey: "reports.skuCostMargin",
    descKey: "reports.skuCostMarginDesc",
  },
  {
    id: "balance-sheet",
    href: "/dashboards/reports/balance-sheet",
    icon: Scale,
    titleKey: "reports.balanceSheet",
    descKey: "reports.balanceSheetDesc",
  },
  {
    id: "income-statement",
    href: "/dashboards/reports/income-statement",
    icon: Landmark,
    titleKey: "reports.incomeStatement",
    descKey: "reports.incomeStatementDesc",
  },
];

export function visibleReports(
  assigned: string[] | null | undefined,
): DashboardEntry[] {
  if (!assigned) return IMPLEMENTED_REPORTS;
  const set = new Set(assigned);
  return IMPLEMENTED_REPORTS.filter((d) => set.has(d.id));
}
