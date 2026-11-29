import { LogOut } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { LanguageSwitch } from "@/components/LanguageSwitch";
import { AttendanceKiosk } from "@/components/hr/AttendanceKiosk";
import { useAuth } from "@/contexts/AuthContext";
import { useLanguage } from "@/contexts/LanguageContext";

/**
 * The whole screen for an HR (kiosk) user: no sidebar, no links, only the scan
 * panel and today's list. Signing out is the single way off it.
 */
export function KioskScreen() {
  const { logout } = useAuth();
  const { t } = useLanguage();
  return (
    <div className="min-h-screen bg-gray-50">
      <header className="flex items-center justify-between gap-4 border-b bg-white px-6 py-4">
        <h1 className="text-2xl font-medium text-gray-900">{t("hr.kioskTitle")}</h1>
        <div className="flex items-center gap-3">
          <LanguageSwitch />
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="ghost" size="sm" className="gap-2 text-muted-foreground">
                <LogOut className="h-4 w-4" />
                {t("hr.signOut")}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("hr.signOutTitle")}</AlertDialogTitle>
                <AlertDialogDescription>{t("hr.signOutDescription")}</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
                <AlertDialogAction onClick={logout}>{t("hr.signOut")}</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      </header>
      <main className="mx-auto max-w-4xl p-6">
        <AttendanceKiosk />
      </main>
    </div>
  );
}
