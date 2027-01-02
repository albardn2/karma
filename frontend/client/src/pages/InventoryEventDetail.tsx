import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRoute } from "wouter";
import { apiRequest } from "@/lib/queryClient";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { AppLayout } from "@/components/layout/AppLayout";
import { useToast } from "@/hooks/use-toast";
import { ArrowLeft, Copy, Check, Calendar } from "lucide-react";
import { Link } from "wouter";
import { useLanguage } from "@/contexts/LanguageContext";

interface InventoryEvent {
  uuid: string;
  inventory_uuid: string;
  material_uuid: string;
  event_type: string;
  quantity: number;
  notes?: string;
  reason?: string | null;
  process_uuid?: string | null;
  stock_count_uuid?: string | null;
  cost_per_unit?: number;
  currency?: string;
  affect_original: boolean;
  created_at: string;
  is_deleted: boolean;
}

export default function InventoryEventDetail() {
  const { t, te } = useLanguage();
  const [, params] = useRoute("/inventory-events/:uuid");
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const { toast } = useToast();

  // Fetch inventory event data
  const { data: inventoryEvent, isLoading } = useQuery<InventoryEvent>({
    queryKey: ["/inventory-event/", params?.uuid],
    queryFn: async () => {
      return await apiRequest(`/inventory-event/${params?.uuid}`);
    },
    enabled: !!params?.uuid,
  });

  const fieldLabels: Record<string, string> = {
    "UUID": t('inventoryEvents.uuid'),
    "Inventory UUID": t('inventoryEvents.inventoryUuid'),
    "Material UUID": t('inventoryEvents.materialUuid'),
    "Quantity": t('common.quantity'),
    "Cost per Unit": t('inventoryEvents.costPerUnit'),
    "Created At": t('common.createdAt'),
    "Notes": t('common.notes'),
  };

  const copyToClipboard = async (text: string, field: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedField(field);
      setTimeout(() => setCopiedField(null), 2000);
      toast({
        title: t('inventoryEvents.copied'),
        description: t('inventoryEvents.copiedToClipboard', { field: fieldLabels[field] ?? field }),
      });
    } catch (err) {
      toast({
        title: t('common.error'),
        description: t('inventoryEvents.copyFailed'),
        variant: "destructive",
      });
    }
  };

  if (isLoading) {
    return (
      <AppLayout>
        <div className="space-y-6 p-6">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-96 w-full" />
        </div>
      </AppLayout>
    );
  }

  if (!inventoryEvent) {
    return (
      <AppLayout>
        <div className="space-y-6 p-6">
          <div className="text-center">
            <h1 className="text-2xl font-bold">{t('inventoryEvents.notFoundTitle')}</h1>
            <Link href="/inventory-events">
              <Button className="mt-4">
                <ArrowLeft className="h-4 w-4 me-2" />
                {t('inventoryEvents.backToList')}
              </Button>
            </Link>
          </div>
        </div>
      </AppLayout>
    );
  }

  // where this movement came from, and the only place it can be changed
  const source = inventoryEvent.process_uuid
    ? `/processes/${inventoryEvent.process_uuid}`
    : inventoryEvent.stock_count_uuid
    ? `/stock-counts/${inventoryEvent.stock_count_uuid}`
    : null;

  return (
    <AppLayout>
      <div className="space-y-6 p-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            <Link href="/inventory-events">
              <Button variant="outline" size="icon">
                <ArrowLeft className="h-4 w-4" />
              </Button>
            </Link>
            <div>
              <h1 className="text-2xl font-bold">{t('inventoryEvents.detailsTitle')}</h1>
              <p className="text-muted-foreground">{te(inventoryEvent.event_type)}</p>
            </div>
          </div>
          {source && (
            <Link href={source}>
              <Button variant="outline" data-testid="open-source">{t('inventoryEvents.openSource')}</Button>
            </Link>
          )}
        </div>
        <p className="text-sm text-muted-foreground">{t('inventoryEvents.readOnly')}</p>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-gradient-to-br from-[#5469D4] via-[#6B73E0] to-[#8B5CF6]">
                <Calendar className="h-4 w-4 text-white" />
              </div>
              {t('inventoryEvents.infoTitle')}
            </CardTitle>
          </CardHeader>
          <CardContent>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-4">
                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.uuid')}</p>
                      <p className="text-sm">{inventoryEvent.uuid}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="opacity-0 group-hover:opacity-100 transition-opacity"
                      onClick={() => copyToClipboard(inventoryEvent.uuid, "UUID")}
                    >
                      {copiedField === "UUID" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </Button>
                  </div>

                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.inventoryUuid')}</p>
                      <p className="text-sm">{inventoryEvent.inventory_uuid}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="opacity-0 group-hover:opacity-100 transition-opacity"
                      onClick={() => copyToClipboard(inventoryEvent.inventory_uuid, "Inventory UUID")}
                    >
                      {copiedField === "Inventory UUID" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </Button>
                  </div>

                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.materialUuid')}</p>
                      <p className="text-sm">{inventoryEvent.material_uuid}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="opacity-0 group-hover:opacity-100 transition-opacity"
                      onClick={() => copyToClipboard(inventoryEvent.material_uuid, "Material UUID")}
                    >
                      {copiedField === "Material UUID" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </Button>
                  </div>

                  <div>
                    <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.eventType')}</p>
                    <Badge variant="outline" className="mt-1">
                      {te(inventoryEvent.event_type)}
                    </Badge>
                    {inventoryEvent.reason && (
                      <span className="ms-2 text-sm">{t(`stockReason.${inventoryEvent.reason}`)}</span>
                    )}
                  </div>
                </div>

                <div className="space-y-4">
                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('common.quantity')}</p>
                      <p className="text-sm">{inventoryEvent.quantity}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="opacity-0 group-hover:opacity-100 transition-opacity"
                      onClick={() => copyToClipboard(String(inventoryEvent.quantity), "Quantity")}
                    >
                      {copiedField === "Quantity" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </Button>
                  </div>

                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.costPerUnit')}</p>
                      <p className="text-sm">{inventoryEvent.cost_per_unit ? `${inventoryEvent.cost_per_unit} ${inventoryEvent.currency || ''}` : t('inventoryEvents.notAvailable')}</p>
                    </div>
                    {inventoryEvent.cost_per_unit && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="opacity-0 group-hover:opacity-100 transition-opacity"
                        onClick={() => copyToClipboard(`${inventoryEvent.cost_per_unit} ${inventoryEvent.currency || ''}`, "Cost per Unit")}
                      >
                        {copiedField === "Cost per Unit" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                      </Button>
                    )}
                  </div>

                  <div>
                    <p className="text-sm font-medium text-muted-foreground">{t('inventoryEvents.affectsOriginal')}</p>
                    <Badge variant={inventoryEvent.affect_original ? "default" : "secondary"} className="mt-1">
                      {inventoryEvent.affect_original ? t('common.yes') : t('common.no')}
                    </Badge>
                  </div>

                  <div className="flex items-center justify-between group">
                    <div>
                      <p className="text-sm font-medium text-muted-foreground">{t('common.createdAt')}</p>
                      <p className="text-sm">{new Date(inventoryEvent.created_at).toLocaleString()}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="opacity-0 group-hover:opacity-100 transition-opacity"
                      onClick={() => copyToClipboard(new Date(inventoryEvent.created_at).toLocaleString(), "Created At")}
                    >
                      {copiedField === "Created At" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </Button>
                  </div>
                </div>

                {inventoryEvent.notes && (
                  <div className="md:col-span-2">
                    <div className="flex items-start justify-between group">
                      <div className="flex-1">
                        <p className="text-sm font-medium text-muted-foreground">{t('common.notes')}</p>
                        <p className="text-sm mt-1">{inventoryEvent.notes}</p>
                      </div>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="opacity-0 group-hover:opacity-100 transition-opacity"
                        onClick={() => copyToClipboard(inventoryEvent.notes!, "Notes")}
                      >
                        {copiedField === "Notes" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                      </Button>
                    </div>
                  </div>
                )}
              </div>
          </CardContent>
        </Card>
      </div>
    </AppLayout>
  );
}