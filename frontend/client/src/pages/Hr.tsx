import { AppLayout } from "@/components/layout/AppLayout";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AttendanceKiosk } from "@/components/hr/AttendanceKiosk";
import { AttendanceAnalytics } from "@/components/hr/AttendanceAnalytics";
import { useAuth } from "@/contexts/AuthContext";
import { useLanguage } from "@/contexts/LanguageContext";

/**
 * The HR module as an admin sees it: the kiosk, plus attendance analytics.
 * HR (kiosk) users never reach this page; ProtectedRoute shows them the
 * kiosk alone.
 */
export default function Hr() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const scope: string = (user as any)?.permission_scope ?? (user as any)?.permissionScope ?? "";
  const isAdmin = scope.includes("admin") || scope.includes("superuser");

  return (
    <AppLayout>
      <div className="p-4 lg:p-8 space-y-6">
        <h1 className="text-3xl font-medium text-gray-900 dark:text-gray-100">{t("nav.hr")}</h1>
        <Tabs defaultValue="kiosk">
          <TabsList>
            <TabsTrigger value="kiosk">{t("hr.tabKiosk")}</TabsTrigger>
            {isAdmin && <TabsTrigger value="analytics">{t("hr.tabAnalytics")}</TabsTrigger>}
          </TabsList>
          <TabsContent value="kiosk" className="pt-4">
            <AttendanceKiosk />
          </TabsContent>
          {isAdmin && (
            <TabsContent value="analytics" className="pt-4">
              <AttendanceAnalytics />
            </TabsContent>
          )}
        </Tabs>
      </div>
    </AppLayout>
  );
}
