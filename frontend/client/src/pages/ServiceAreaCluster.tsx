import { useCallback, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "wouter";
import type L from "leaflet";
import { AlertTriangle, ArrowLeft, Check, Loader2, Shuffle, Sparkles } from "lucide-react";
import { AppLayout } from "@/components/layout/AppLayout";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { ServiceAreaDrawMap } from "@/components/service-areas/ServiceAreaDrawMap";
import {
  ClusterPreviewLayer,
  clusterColor,
  type ClusterPreviewArea,
  type ClusterPreviewPoint,
} from "@/components/service-areas/ClusterPreviewLayer";
import type { QueryNodePayload } from "@/components/customers/CustomerQueryToolbar";
import { useLanguage } from "@/contexts/LanguageContext";

interface ClusterPreview {
  areas: ClusterPreviewArea[];
  points: ClusterPreviewPoint[];
  k: number;
  matched_outside_boundary: number;
  overlapping_service_areas: { uuid: string; name: string }[];
  warnings: string[];
}

interface PreviewInputs {
  boundary: string;
  query: QueryNodePayload | null;
  k: number | null;
  min_size: number | null;
  max_size: number | null;
  seed: number;
}

const WARNING_KEYS: Record<string, string> = {
  merged_enclosed: "serviceAreas.cluster.warnMergedEnclosed",
  location_over_max: "serviceAreas.cluster.warnLocationOverMax",
  below_min: "serviceAreas.cluster.warnBelowMin",
  above_max: "serviceAreas.cluster.warnAboveMax",
};

/** "" -> null, otherwise a positive whole number or NaN (invalid). */
const parseCount = (raw: string): number | null => {
  const v = raw.trim();
  if (v === "") return null;
  const n = Number(v);
  return Number.isInteger(n) && n >= 1 ? n : NaN;
};

function Step({ n, title, done, children }: { n: number; title: string; done?: boolean; children: React.ReactNode }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
            done ? "bg-green-600 text-white" : "bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-200"
          }`}
        >
          {done ? <Check className="h-3.5 w-3.5" /> : n}
        </span>
        <h2 className="text-sm font-semibold">{title}</h2>
      </div>
      <div className="ps-8 space-y-2">{children}</div>
    </div>
  );
}

/**
 * Create several service areas at once by clustering customers.
 *
 * Draw the boundary, optionally narrow the customers with the query bar, set
 * the clustering, run it, then review and create. The server proposes the
 * shapes (POST /service-area/cluster-preview): they tile the boundary exactly,
 * so neighbouring areas share their edges and nothing inside it is left out.
 * Review can rename or leave out an area but not reshape one; reshaping an
 * area afterwards is what the edit page is for.
 */
export default function ServiceAreaCluster() {
  const { t } = useLanguage();
  const [, setLocation] = useLocation();
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const [boundary, setBoundary] = useState("");
  const [query, setQuery] = useState<QueryNodePayload | null>(null);
  const [kRaw, setKRaw] = useState("");
  const [minRaw, setMinRaw] = useState("");
  const [maxRaw, setMaxRaw] = useState("");
  const [seed, setSeed] = useState(0);

  const [preview, setPreview] = useState<ClusterPreview | null>(null);
  const [previewInputs, setPreviewInputs] = useState<PreviewInputs | null>(null);
  const [template, setTemplate] = useState(() => t("serviceAreas.cluster.defaultTemplate"));
  const [overrides, setOverrides] = useState<Record<number, string>>({});
  const [excluded, setExcluded] = useState<Set<number>>(new Set());

  const k = parseCount(kRaw);
  const minSize = parseCount(minRaw);
  const maxSize = parseCount(maxRaw);

  const settingsError = useMemo(() => {
    if ([k, minSize, maxSize].some((v) => Number.isNaN(v))) return t("serviceAreas.cluster.errWholeNumbers");
    if (k === null && maxSize === null) return t("serviceAreas.cluster.errKOrMax");
    if (minSize !== null && maxSize !== null && minSize > maxSize) return t("serviceAreas.cluster.errMinOverMax");
    return null;
  }, [k, minSize, maxSize, t]);

  const currentInputs = (s: number): PreviewInputs => ({
    boundary,
    query,
    k,
    min_size: minSize,
    max_size: maxSize,
    seed: s,
  });
  const stale =
    !!previewInputs && JSON.stringify(previewInputs) !== JSON.stringify(currentInputs(previewInputs.seed));

  const previewMutation = useMutation({
    mutationFn: async (inputs: PreviewInputs): Promise<ClusterPreview> =>
      apiRequest("/service-area/cluster-preview", {
        method: "POST",
        body: {
          boundary: inputs.boundary,
          query: inputs.query ? { expression: inputs.query } : null,
          k: inputs.k,
          min_size: inputs.min_size,
          max_size: inputs.max_size,
          seed: inputs.seed,
        },
      }),
    onSuccess: (data, inputs) => {
      setPreview(data);
      setPreviewInputs(inputs);
      setOverrides({});
      setExcluded(new Set());
    },
    onError: (error: unknown) => {
      toast({
        title: t("serviceAreas.cluster.runFailed"),
        description: apiErrorMessage(error, t("serviceAreas.cluster.runFailed")),
        variant: "destructive",
      });
    },
  });

  const run = (s: number) => {
    if (!boundary || settingsError || previewMutation.isPending) return;
    setSeed(s);
    previewMutation.mutate(currentInputs(s));
  };

  // names follow the template, numbered 1..n over the areas being created, so
  // leaving one out does not leave a gap in the numbering
  const names = useMemo(() => {
    const out: Record<number, string> = {};
    let n = 0;
    for (const area of preview?.areas ?? []) {
      if (excluded.has(area.index)) continue;
      n += 1;
      out[area.index] = overrides[area.index] ?? template.replace(/\{n\}/g, String(n));
    }
    return out;
  }, [preview, excluded, overrides, template]);

  const included = (preview?.areas ?? []).filter((a) => !excluded.has(a.index));
  const nameError = useMemo(() => {
    const list = included.map((a) => (names[a.index] ?? "").trim());
    if (list.some((n) => !n)) return t("serviceAreas.cluster.errNameEmpty");
    if (new Set(list).size !== list.length) return t("serviceAreas.cluster.errNameRepeated");
    if (list.some((n) => n.length > 120)) return t("serviceAreas.cluster.errNameLong");
    return null;
  }, [included, names, t]);

  const createMutation = useMutation({
    mutationFn: async () =>
      apiRequest("/service-area/batch", {
        method: "POST",
        body: {
          areas: included.map((a) => ({ name: names[a.index].trim(), geometry: a.geometry })),
        },
      }),
    onSuccess: (created: unknown[]) => {
      queryClient.invalidateQueries({ queryKey: ["/service-area/"] });
      toast({
        title: t("common.success"),
        description: t("serviceAreas.cluster.createSuccess", { count: created.length }),
      });
      setLocation("/service-areas");
    },
    onError: (error: unknown) => {
      toast({
        title: t("common.error"),
        description: apiErrorMessage(error, t("serviceAreas.createError")),
        variant: "destructive",
      });
    },
  });

  const canCreate =
    !!preview && !stale && included.length > 0 && !nameError && !createMutation.isPending;

  const toggleArea = (index: number, on: boolean) =>
    setExcluded((prev) => {
      const next = new Set(prev);
      if (on) next.delete(index);
      else next.add(index);
      return next;
    });

  // map labels: the name an area will get, or that it will not be created
  const labels = useMemo(() => {
    const out: Record<number, string> = { ...names };
    for (const index of Array.from(excluded)) out[index] = t("serviceAreas.cluster.excluded");
    return out;
  }, [names, excluded, t]);

  const renderOverlay = useCallback(
    (map: L.Map) => (
      <ClusterPreviewLayer
        map={map}
        areas={preview?.areas ?? null}
        points={preview?.points ?? null}
        labels={labels}
        excluded={excluded}
        fallbackPointLabel={t("serviceAreas.overlayCustomer")}
      />
    ),
    [preview, labels, excluded, t],
  );

  const cancel = () => setLocation("/service-areas");

  return (
    <AppLayout>
      <div className="p-4 md:p-8 space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="flex items-center gap-4">
            <Button variant="ghost" size="sm" onClick={cancel}>
              <ArrowLeft className="h-4 w-4 me-2" />
              {t("common.back")}
            </Button>
            <div>
              <h1 className="text-2xl md:text-3xl font-semibold text-gray-900 dark:text-gray-100">
                {t("serviceAreas.cluster.title")}
              </h1>
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                {t("serviceAreas.cluster.subtitle")}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <Button variant="outline" onClick={cancel} disabled={createMutation.isPending}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={() => canCreate && createMutation.mutate()}
              disabled={!canCreate}
              className="bg-[#5469D4] hover:bg-[#4356C7] text-white"
              data-testid="create-clustered-areas"
            >
              {createMutation.isPending && <Loader2 className="h-4 w-4 me-2 animate-spin" />}
              {preview
                ? t("serviceAreas.cluster.createN", { count: included.length })
                : t("serviceAreas.cluster.createAreas")}
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-[minmax(300px,360px)_1fr] gap-6 items-start">
          <Card className="lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)] lg:overflow-y-auto">
            <CardContent className="p-5 space-y-6">
              <Step n={1} title={t("serviceAreas.cluster.stepBoundary")} done={!!boundary}>
                <p className="text-sm text-muted-foreground">
                  {boundary ? t("serviceAreas.cluster.boundaryDrawn") : t("serviceAreas.cluster.boundaryHint")}
                </p>
              </Step>

              <Step n={2} title={t("serviceAreas.cluster.stepCustomers")} done={!!query}>
                <p className="text-sm text-muted-foreground">
                  {query ? t("serviceAreas.cluster.queryApplied") : t("serviceAreas.cluster.queryHint")}
                </p>
              </Step>

              <Step n={3} title={t("serviceAreas.cluster.stepSettings")}>
                <div className="grid grid-cols-3 gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="cluster-k" className="text-xs">{t("serviceAreas.cluster.k")}</Label>
                    <Input
                      id="cluster-k"
                      inputMode="numeric"
                      placeholder={t("serviceAreas.cluster.kAuto")}
                      value={kRaw}
                      onChange={(e) => setKRaw(e.target.value)}
                      data-testid="cluster-k"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cluster-min" className="text-xs">{t("serviceAreas.cluster.min")}</Label>
                    <Input
                      id="cluster-min"
                      inputMode="numeric"
                      placeholder="—"
                      value={minRaw}
                      onChange={(e) => setMinRaw(e.target.value)}
                      data-testid="cluster-min"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cluster-max" className="text-xs">{t("serviceAreas.cluster.max")}</Label>
                    <Input
                      id="cluster-max"
                      inputMode="numeric"
                      placeholder="—"
                      value={maxRaw}
                      onChange={(e) => setMaxRaw(e.target.value)}
                      data-testid="cluster-max"
                    />
                  </div>
                </div>
                <p className="text-xs text-muted-foreground">{t("serviceAreas.cluster.settingsHint")}</p>
                {/* nothing typed yet is not a mistake: the hint above says what to
                    set, and Run stays disabled until it is */}
                {settingsError && (kRaw || minRaw || maxRaw) && (
                  <p className="text-xs text-destructive">{settingsError}</p>
                )}
              </Step>

              <Step n={4} title={t("serviceAreas.cluster.stepRun")} done={!!preview && !stale}>
                <div className="flex gap-2">
                  <Button
                    className="flex-1"
                    onClick={() => run(seed)}
                    disabled={!boundary || !!settingsError || previewMutation.isPending}
                    data-testid="run-clustering"
                  >
                    {previewMutation.isPending ? (
                      <Loader2 className="h-4 w-4 me-2 animate-spin" />
                    ) : (
                      <Sparkles className="h-4 w-4 me-2" />
                    )}
                    {t("serviceAreas.cluster.run")}
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => run(seed + 1)}
                    disabled={!boundary || !!settingsError || previewMutation.isPending || !preview}
                    title={t("serviceAreas.cluster.shuffleHint")}
                    data-testid="shuffle-clustering"
                  >
                    <Shuffle className="h-4 w-4 me-2" />
                    {t("serviceAreas.cluster.shuffle")}
                  </Button>
                </div>
                {!boundary && (
                  <p className="text-xs text-muted-foreground">{t("serviceAreas.cluster.drawFirst")}</p>
                )}
                {stale && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">{t("serviceAreas.cluster.stale")}</p>
                )}
              </Step>

              {preview && (
                <Step n={5} title={t("serviceAreas.cluster.stepReview")}>
                  <p className="text-sm text-muted-foreground">
                    {t("serviceAreas.cluster.summary", {
                      areas: preview.areas.length,
                      customers: preview.points.length,
                    })}
                  </p>
                  {preview.matched_outside_boundary > 0 && (
                    <p className="text-xs text-muted-foreground">
                      {t("serviceAreas.cluster.outside", { count: preview.matched_outside_boundary })}
                    </p>
                  )}

                  {(preview.overlapping_service_areas.length > 0 || preview.warnings.length > 0) && (
                    <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200 space-y-1">
                      {preview.overlapping_service_areas.length > 0 && (
                        <p className="flex gap-2">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                          <span>
                            {t("serviceAreas.cluster.overlaps", {
                              names: preview.overlapping_service_areas
                                .map((a) => a.name)
                                .join(t("serviceAreas.cluster.listSeparator")),
                            })}
                          </span>
                        </p>
                      )}
                      {preview.warnings.map((code) => (
                        <p key={code} className="flex gap-2">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                          <span>{t(WARNING_KEYS[code] ?? "serviceAreas.cluster.warnGeneric")}</span>
                        </p>
                      ))}
                    </div>
                  )}

                  <div className="space-y-1">
                    <Label htmlFor="cluster-template" className="text-xs">
                      {t("serviceAreas.cluster.template")}
                    </Label>
                    <Input
                      id="cluster-template"
                      value={template}
                      onChange={(e) => {
                        setTemplate(e.target.value);
                        setOverrides({});
                      }}
                      data-testid="cluster-template"
                    />
                    <p className="text-xs text-muted-foreground">{t("serviceAreas.cluster.templateHint")}</p>
                  </div>

                  <ul className="space-y-1.5" data-testid="cluster-area-list">
                    {preview.areas.map((area) => {
                      const on = !excluded.has(area.index);
                      return (
                        <li key={area.index} className="flex items-center gap-2">
                          <Checkbox
                            checked={on}
                            onCheckedChange={(v) => toggleArea(area.index, v === true)}
                            aria-label={t("serviceAreas.cluster.includeArea")}
                          />
                          <span
                            className="h-3 w-3 shrink-0 rounded-sm"
                            style={{ backgroundColor: on ? clusterColor(area.index) : "#9CA3AF" }}
                          />
                          <Input
                            className="h-8 text-sm"
                            value={on ? names[area.index] ?? "" : ""}
                            placeholder={on ? "" : t("serviceAreas.cluster.excluded")}
                            disabled={!on}
                            onChange={(e) =>
                              setOverrides((prev) => ({ ...prev, [area.index]: e.target.value }))
                            }
                          />
                          <span className="w-12 shrink-0 text-end text-xs tabular-nums text-muted-foreground">
                            {area.customer_count}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                  {nameError && <p className="text-xs text-destructive">{nameError}</p>}
                </Step>
              )}
            </CardContent>
          </Card>

          <div className="min-w-0">
            <ServiceAreaDrawMap
              onGeometryChange={setBoundary}
              initialGeometry=""
              onQueryChange={setQuery}
              renderOverlay={renderOverlay}
            />
          </div>
        </div>
      </div>
    </AppLayout>
  );
}
