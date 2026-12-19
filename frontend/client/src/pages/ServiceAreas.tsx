import { useCallback, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "wouter";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useToast } from "@/hooks/use-toast";
import { Checkbox } from "@/components/ui/checkbox";
import { AppLayout } from "@/components/layout/AppLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Map, MapPin, ArrowRight, Plus, Loader2, Sparkles, Trash2 } from "lucide-react";
import { ServiceAreaFilters } from "@/components/service-areas/ServiceAreaFilters";
import { ServiceAreaMap } from "@/components/service-areas/ServiceAreaMap";
import { useLanguage } from "@/contexts/LanguageContext";

interface ServiceArea {
  uuid: string;
  created_by_uuid?: string;
  name: string;
  description?: string;
  geometry: string;
  created_at: string;
  is_deleted: boolean;
}

interface ServiceAreaPage {
  items: ServiceArea[];
  total_count: number;
  page: number;
  per_page: number;
  pages: number;
}

interface ServiceAreaFilters {
  uuid?: string;
  created_by_uuid?: string;
  name?: string;
  intersects_polygon?: string;
  page: number;
  per_page: number;
}

// the confirm dialog names this many areas, then "and N more"
const CONFIRM_NAMES_SHOWN = 8;

export default function ServiceAreas() {
  const { t } = useLanguage();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  // uuid -> name. Kept across pages and filters, so a selection can be built
  // up page by page; the bar always says how many are picked in total.
  const [selected, setSelected] = useState<Record<string, string>>({});
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const [perPage, setPerPage] = useState(20);
  const [filters, setFilters] = useState<Omit<ServiceAreaFilters, 'page' | 'per_page'>>({});
  const [selectedTab, setSelectedTab] = useState("list");
  const [mapKey, setMapKey] = useState(0);
  // an unsaved boundary edit on the map tab, and a tab switch waiting on it
  const [mapDirty, setMapDirty] = useState(false);
  const [pendingTab, setPendingTab] = useState<string | null>(null);

  // Fetch service areas data for list view
  const { data: serviceAreaData, isLoading } = useQuery<ServiceAreaPage>({
    queryKey: ["/service-area/", currentPage, perPage, filters],
    queryFn: async ({ queryKey }) => {
      const [, page, per_page, currentFilters] = queryKey;
      const params = new URLSearchParams({
        page: String(page),
        per_page: String(per_page),
        ...(currentFilters as Record<string, string>)
      });
      
      // Remove empty values
      Object.keys(currentFilters as Record<string, string>).forEach(key => {
        if (!(currentFilters as Record<string, string>)[key]) {
          params.delete(key);
        }
      });

      return await apiRequest(`/service-area/?${params.toString()}`);
    },
    enabled: selectedTab === "list",
  });

  // Fetch service areas data for map view with current filters
  // Keyed ["/service-area/", "map", filters] rather than ["/service-area/map",
  // filters]: react-query matches prefixes element by element, so the old single
  // "/service-area/map" string was NOT matched by the ["/service-area/"]
  // invalidations that create, edit and delete already fire — this map never
  // refreshed after a change made anywhere else.
  const {
    data: mapServiceAreaData,
    isLoading: isMapInitialLoad,
    isPlaceholderData: isMapStale,
  } = useQuery<ServiceAreaPage>({
    queryKey: ["/service-area/", "map", filters],
    queryFn: async ({ queryKey }) => {
      const [, , currentFilters] = queryKey;
      const params = new URLSearchParams({
        page: "1",
        per_page: "100", // Get items for map display
        ...(currentFilters as Record<string, string>)
      });
      
      // Remove empty values
      Object.keys(currentFilters as Record<string, string>).forEach(key => {
        if (!(currentFilters as Record<string, string>)[key]) {
          params.delete(key);
        }
      });

      return await apiRequest(`/service-area/?${params.toString()}`);
    },
    enabled: selectedTab === "map",
    staleTime: 0,
    // Panning remints the key. Without this the map goes data-less for a beat,
    // the loading flag flips, and the map UNMOUNTS mid-gesture — which would throw
    // away an in-progress boundary edit. Serve the previous viewport's areas
    // until the new ones land.
    placeholderData: (prev) => prev,
  });

  const handleFilterChange = (newFilters: typeof filters) => {
    setFilters(newFilters);
    setCurrentPage(1); // Reset to first page when filtering
  };

  // Leaving the map tab unmounts the map, and an unsaved boundary edit dies with
  // it — silently, because an in-app unmount fires no beforeunload. So the tab
  // REQUEST is separated from applying it: with unsaved work the request is held
  // until the user answers.
  const applyTabChange = useCallback((tab: string) => {
    setSelectedTab(tab);
    if (tab === "map") {
      // Force map remount when switching to map view
      setMapKey((prev) => prev + 1);
    }
  }, []);

  const handleTabChange = useCallback(
    (tab: string) => {
      if (mapDirty && tab !== "map") {
        setPendingTab(tab);
        return;
      }
      applyTabChange(tab);
    },
    [mapDirty, applyTabChange],
  );

  const handlePerPageChange = (newPerPage: number) => {
    setPerPage(newPerPage);
    setCurrentPage(1); // Reset to first page when changing per page
  };

  const handlePageChange = (page: number) => {
    setCurrentPage(page);
    // Scroll to top when page changes
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const selectedCount = Object.keys(selected).length;

  const toggleSelected = (area: { uuid: string; name: string }, on: boolean) =>
    setSelected((prev) => {
      const next = { ...prev };
      if (on) next[area.uuid] = area.name;
      else delete next[area.uuid];
      return next;
    });

  const batchDeleteMutation = useMutation({
    mutationFn: async (uuids: string[]) =>
      apiRequest("/service-area/batch", { method: "DELETE", body: { uuids } }),
    onSuccess: (deleted: unknown[]) => {
      setSelected({});
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: ["/service-area/"] });
      toast({
        title: t("common.success"),
        description: t("serviceAreas.batchDeleteSuccess", { count: deleted.length }),
      });
    },
    onError: (error: unknown) => {
      // all or none on the server, so nothing changed: keep the selection
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: ["/service-area/"] });
      toast({
        title: t("common.error"),
        description: apiErrorMessage(error, t("serviceAreas.batchDeleteError")),
        variant: "destructive",
      });
    },
  });

  const totalCount = serviceAreaData?.total_count || 0;
  const totalPages = Math.ceil(totalCount / perPage);

  // `?.items || []` minted a fresh array on every render while data was
  // undefined, re-running the map's layer effects for no reason
  const mapServiceAreas = useMemo(
    () => mapServiceAreaData?.items ?? [],
    [mapServiceAreaData],
  );

  if (isLoading && selectedTab === "list") {
    return (
      <AppLayout>
        <div className="space-y-6 p-6">
          <div className="flex items-center justify-between">
            <Skeleton className="h-8 w-48" />
            <Skeleton className="h-10 w-32" />
          </div>
          <div className="grid gap-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-32" />
            ))}
          </div>
        </div>
      </AppLayout>
    );
  }

  const serviceAreas = serviceAreaData?.items || [];
  const pageSelectedCount = serviceAreas.filter((a) => selected[a.uuid] !== undefined).length;
  const pageAllSelected = serviceAreas.length > 0 && pageSelectedCount === serviceAreas.length;
  const selectedNames = Object.values(selected).sort((a, b) => a.localeCompare(b));

  return (
    <AppLayout>
      <div className="space-y-6 p-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{t('nav.serviceAreas')}</h1>
            <p className="text-muted-foreground">
              {selectedTab === "list"
                ? serviceAreaData ? t('serviceAreas.areasCount', { count: serviceAreaData.total_count }) : t('common.loading')
                : mapServiceAreaData ? t('serviceAreas.areasCount', { count: mapServiceAreaData.total_count }) : t('common.loading')
              }
            </p>
          </div>
          <div className="flex items-center gap-4">
            <ServiceAreaFilters
              filters={filters}
              onFiltersChange={handleFilterChange}
              totalCount={selectedTab === "list" ? (serviceAreaData?.total_count || 0) : (mapServiceAreaData?.total_count || 0)}
              perPage={perPage}
              onPerPageChange={handlePerPageChange}
            />
            <Link href="/service-areas/cluster">
              <Button variant="outline" data-testid="cluster-service-areas">
                <Sparkles className="h-4 w-4 me-2" />
                {t('serviceAreas.cluster.open')}
              </Button>
            </Link>
            <Link href="/service-areas/create">
              <Button className="bg-[#5469D4] hover:bg-[#4356C7] text-white" data-testid="add-service-area">
                <Plus className="h-4 w-4 me-2" />
                {t('serviceAreas.addServiceArea')}
              </Button>
            </Link>
          </div>
        </div>

        <Tabs value={selectedTab} onValueChange={handleTabChange} className="space-y-6">
          <TabsList>
            <TabsTrigger value="list">{t('serviceAreas.listView')}</TabsTrigger>
            <TabsTrigger value="map">{t('serviceAreas.mapView')}</TabsTrigger>
          </TabsList>

          <TabsContent value="list" className="space-y-4">
            {serviceAreas.length === 0 ? (
              <div className="text-center py-12">
                <div className="flex items-center justify-center w-16 h-16 rounded-full bg-gradient-to-br from-[#5469D4] via-[#6B73E0] to-[#8B5CF6] mx-auto mb-4">
                  <Map className="h-8 w-8 text-white" />
                </div>
                <h3 className="text-lg font-semibold mb-2">{t('serviceAreas.noAreasFound')}</h3>
                <p className="text-muted-foreground mb-6 max-w-md mx-auto">
                  {Object.values(filters).some(value => value && value !== "")
                    ? t('serviceAreas.noMatchFilters')
                    : t('serviceAreas.emptyGetStarted')}
                </p>
                <Link href="/service-areas/create">
              <Button className="bg-[#5469D4] hover:bg-[#4356C7] text-white" data-testid="add-service-area">
                <Plus className="h-4 w-4 me-2" />
                {t('serviceAreas.addServiceArea')}
              </Button>
            </Link>
              </div>
            ) : (
              <>
                {/* Selection bar. Sticky so Delete stays in reach while
                    ticking down a long page. */}
                <div
                  className="sticky top-0 z-10 flex flex-wrap items-center gap-3 rounded-lg border bg-background/95 px-4 py-2 backdrop-blur"
                  data-testid="service-area-selection-bar"
                >
                  <Checkbox
                    id="select-page-areas"
                    // not "indeterminate": the shared Checkbox draws the same
                    // tick for it, which read as "all selected" with 2 of 20
                    checked={pageAllSelected}
                    onCheckedChange={(v) => {
                      for (const area of serviceAreas) toggleSelected(area, v === true);
                    }}
                    aria-label={t("serviceAreas.selectPage")}
                    data-testid="select-page-areas"
                  />
                  <label htmlFor="select-page-areas" className="text-sm cursor-pointer select-none">
                    {t("serviceAreas.selectPage")}
                  </label>
                  {selectedCount > 0 && (
                    <>
                      <span className="text-sm font-medium" data-testid="selected-count">
                        {t("serviceAreas.selectedCount", { count: selectedCount })}
                      </span>
                      <Button variant="ghost" size="sm" onClick={() => setSelected({})}>
                        {t("serviceAreas.clearSelection")}
                      </Button>
                      <Button
                        variant="destructive"
                        size="sm"
                        className="ms-auto"
                        onClick={() => setConfirmDelete(true)}
                        data-testid="delete-selected-areas"
                      >
                        <Trash2 className="h-4 w-4 me-2" />
                        {t("serviceAreas.deleteSelected", { count: selectedCount })}
                      </Button>
                    </>
                  )}
                </div>

                {serviceAreas.map((area) => (
                  <div key={area.uuid} className="flex items-start gap-3">
                  {/* outside the Link: a checkbox inside it would navigate on
                      every tick */}
                  <Checkbox
                    className="mt-8"
                    checked={selected[area.uuid] !== undefined}
                    onCheckedChange={(v) => toggleSelected(area, v === true)}
                    aria-label={t("serviceAreas.selectArea", { name: area.name })}
                    data-testid={`select-area-${area.uuid}`}
                  />
                  <Link href={`/service-areas/${area.uuid}`} className="flex-1 min-w-0">
                    <Card className={`hover:shadow-md transition-all duration-200 cursor-pointer border hover:border-[#5469D4]/20 ${selected[area.uuid] !== undefined ? "border-[#5469D4] ring-1 ring-[#5469D4]/40" : ""}`}>
                      <CardContent className="p-6">
                        <div className="flex items-start justify-between">
                          <div className="space-y-3 flex-1">
                            <div className="flex items-center gap-3">
                              <div className="flex items-center justify-center w-10 h-10 rounded-lg bg-gradient-to-br from-[#5469D4] via-[#6B73E0] to-[#8B5CF6]">
                                <Map className="h-5 w-5 text-white" />
                              </div>
                              <div>
                                <h3 className="font-semibold text-lg">{area.name}</h3>
                                <p className="text-sm text-muted-foreground">{t('serviceAreas.areaId', { id: area.uuid })}</p>
                              </div>
                            </div>
                            
                            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 mt-4">
                              <div>
                                <p className="text-sm font-medium text-muted-foreground">{t('serviceAreas.createdBy')}</p>
                                <p className="text-sm">{area.created_by_uuid || t('serviceAreas.na')}</p>
                              </div>
                              <div>
                                <p className="text-sm font-medium text-muted-foreground">{t('common.createdAt')}</p>
                                <p className="text-sm">{new Date(area.created_at).toLocaleDateString()}</p>
                              </div>
                              <div>
                                <p className="text-sm font-medium text-muted-foreground">{t('common.status')}</p>
                                <Badge variant={area.is_deleted ? "destructive" : "default"}>
                                  {area.is_deleted ? t('serviceAreas.deleted') : t('serviceAreas.active')}
                                </Badge>
                              </div>
                            </div>

                            {area.description && (
                              <div>
                                <p className="text-sm font-medium text-muted-foreground">{t('common.description')}</p>
                                <p className="text-sm">{area.description}</p>
                              </div>
                            )}
                          </div>
                          <ArrowRight className="h-5 w-5 text-muted-foreground flex-shrink-0 ms-4" />
                        </div>
                      </CardContent>
                    </Card>
                  </Link>
                  </div>
                ))}

                {/* Pagination */}
                {totalPages > 1 && (
                  <div className="flex items-center justify-between mt-6">
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handlePageChange(1)}
                        disabled={currentPage === 1}
                      >
                        {t('serviceAreas.firstPage')}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handlePageChange(currentPage - 1)}
                        disabled={currentPage === 1}
                      >
                        {t('common.previous')}
                      </Button>
                      <span className="text-sm text-muted-foreground">
                        {t('serviceAreas.pageOf', { page: currentPage, pages: totalPages })}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handlePageChange(currentPage + 1)}
                        disabled={currentPage === totalPages}
                      >
                        {t('common.next')}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handlePageChange(totalPages)}
                        disabled={currentPage === totalPages}
                      >
                        {t('serviceAreas.lastPage')}
                      </Button>
                    </div>
                    <div className="text-sm text-muted-foreground">
                      {t('serviceAreas.showingAreas', { from: ((currentPage - 1) * perPage) + 1, to: Math.min(currentPage * perPage, totalCount), total: totalCount })}
                    </div>
                  </div>
                )}
              </>
            )}
          </TabsContent>

          <TabsContent value="map" className="space-y-4">
            {/* relative z-0 gives the box its own stacking context: Leaflet's
                own controls carry z-index 1000 and would otherwise paint over
                the mobile nav drawer and swallow the tap that dismisses it.
                Every other map box in the app already does this. */}
            <div dir="ltr" className="relative z-0 h-[600px] rounded-lg border overflow-hidden">
              <ServiceAreaMap
                key={`service-area-map-${mapKey}`}
                serviceAreas={mapServiceAreas}
                filters={filters}
                onFiltersChange={handleFilterChange}
                onDirtyChange={setMapDirty}
              />
              {/* An overlay, NOT a swap: replacing the map with a skeleton
                  unmounted it on every pan, which destroys any state it holds
                  — including a boundary edit in progress. */}
              {/* isLoading alone would never fire again once placeholderData
                  keeps `data` defined — isPlaceholderData is true exactly while
                  the previous viewport's areas stand in for a key still loading,
                  which is the window worth showing. It also stays quiet during
                  the same-key background refetch a boundary save triggers. */}
              {(isMapInitialLoad || isMapStale) && (
                <div className="absolute inset-0 z-[1100] flex items-center justify-center bg-white/60 dark:bg-gray-900/60 pointer-events-none">
                  <Loader2 className="h-6 w-6 animate-spin text-[#5469D4]" />
                </div>
              )}
            </div>
          </TabsContent>
        </Tabs>
      </div>

      <AlertDialog
        open={confirmDelete}
        onOpenChange={(open) => { if (!open && !batchDeleteMutation.isPending) setConfirmDelete(false); }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("serviceAreas.batchDeleteTitle", { count: selectedCount })}</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3">
                <ul className="list-disc ps-5 text-sm text-foreground">
                  {selectedNames.slice(0, CONFIRM_NAMES_SHOWN).map((name) => (
                    <li key={name}>{name}</li>
                  ))}
                  {selectedNames.length > CONFIRM_NAMES_SHOWN && (
                    <li className="list-none text-muted-foreground">
                      {t("serviceAreas.andMore", { count: selectedNames.length - CONFIRM_NAMES_SHOWN })}
                    </li>
                  )}
                </ul>
                <p>{t("serviceAreas.batchDeleteBody")}</p>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={batchDeleteMutation.isPending}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              disabled={batchDeleteMutation.isPending}
              onClick={(e) => {
                // keep the dialog open until the server answers
                e.preventDefault();
                batchDeleteMutation.mutate(Object.keys(selected));
              }}
              data-testid="confirm-batch-delete"
            >
              {batchDeleteMutation.isPending && <Loader2 className="h-4 w-4 me-2 animate-spin" />}
              {t("serviceAreas.deleteSelected", { count: selectedCount })}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Holds a tab switch that would unmount the map and take an unsaved
          boundary edit with it. */}
      <AlertDialog
        open={pendingTab !== null}
        onOpenChange={(open) => { if (!open) setPendingTab(null); }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('serviceAreas.discardChanges')}</AlertDialogTitle>
            <AlertDialogDescription>
              {t('serviceAreas.discardChangesBody')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('common.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const tab = pendingTab;
                setPendingTab(null);
                if (tab) applyTabChange(tab);
              }}
              data-testid="confirm-leave-map-tab"
            >
              {t('serviceAreas.discardChanges')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </AppLayout>
  );
}