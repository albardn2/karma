import { useParams } from "wouter";
import { AppLayout } from "@/components/layout/AppLayout";
import { RecordsView } from "@/components/data-browser/RecordsView";
import { TableList } from "@/components/data-browser/TableList";
import { useLanguage } from "@/contexts/LanguageContext";

/**
 * Read-only, SE16-style raw table viewer for IT Admins (it_support), admins and
 * superusers. The menu entry is hidden from everyone else, but the real gate is the
 * API: every /data-browser request is refused unless the user's row holds one of
 * those roles.
 */
export default function DataBrowser() {
  const { table } = useParams<{ table?: string }>();
  const { t } = useLanguage();

  return (
    <AppLayout>
      <div className="p-4 lg:p-6">
        <div className="space-y-6">
          <div>
            <h1 className="text-2xl font-bold">{t("dataBrowser.title")}</h1>
            <p className="text-muted-foreground">{t("dataBrowser.subtitle")}</p>
          </div>
          {table ? <RecordsView key={table} table={table} /> : <TableList />}
        </div>
      </div>
    </AppLayout>
  );
}
