import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import L from "leaflet";
import { apiRequest } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";
import { parsePolygonWKT, quantizeViewport, viewportToWKT } from "@/lib/geo";
import { setPaneInert } from "./inertPane";
import type { MapLayerStatus } from "./MapLayerToggle";
import type { QueryNodePayload } from "@/components/customers/CustomerQueryToolbar";

export const SERVICE_AREA_LAYER_COLOR = "#D97706"; // amber

interface ServiceAreaOutline {
  uuid: string;
  name: string;
  geometry: string;
}

/** Popup text for an area's customer count. */
export interface AreaCountLabels {
  counting: string;
  failed: string;
  /** No customer query applied: every customer inside. */
  total: (count: number) => string;
  /** A customer query applied: only its matches inside. */
  matching: (count: number) => string;
}

/** The popup wording every map uses for an area's customer count. */
export function useAreaCountLabels(): AreaCountLabels {
  const { t } = useLanguage();
  return {
    counting: t("serviceAreas.areaCountLoading"),
    failed: t("serviceAreas.areaCountFailed"),
    total: (count) => t("serviceAreas.areaCountTotal", { count }),
    matching: (count) => t("serviceAreas.areaCountMatching", { count }),
  };
}

interface AreaCustomerCount {
  /** The applied customer query, or null to count every customer inside. */
  query: QueryNodePayload | null;
  labels: AreaCountLabels;
}

interface ServiceAreaLayerProps {
  map: L.Map;
  enabled: boolean;
  /** False makes the outlines click-through, e.g. while a shape is being drawn. */
  interactive?: boolean;
  /** An area already on the map in another form, such as the one being edited. */
  excludeUuid?: string;
  onStatus?: (status: MapLayerStatus) => void;
  /** When given, clicking an area opens a popup with its customer count. */
  customerCount?: AreaCustomerCount;
}

const PANE = "map-service-areas";
/** The API caps per_page at 100; a viewport with more areas than that is not a real case. */
const PER_PAGE = 100;

/**
 * Existing service areas as dashed read-only outlines, for the part of the map
 * in view. They sit below Leaflet's overlay pane (400), so a polygon being
 * drawn or edited always reads on top of them.
 */
export function ServiceAreaLayer({
  map,
  enabled,
  interactive = true,
  excludeUuid,
  onStatus,
  customerCount,
}: ServiceAreaLayerProps) {
  const queryClient = useQueryClient();
  const [viewport, setViewport] = useState<string>("");
  const layerRef = useRef<L.LayerGroup | null>(null);
  // read at click time, so changing the query never rebuilds the outlines
  const countRef = useRef(customerCount);
  countRef.current = customerCount;

  useEffect(() => {
    if (!map.getPane(PANE)) {
      const pane = map.createPane(PANE);
      pane.style.zIndex = "390";
    }
    if (!layerRef.current) layerRef.current = L.layerGroup().addTo(map);
    return () => {
      layerRef.current?.remove();
      layerRef.current = null;
    };
  }, [map]);

  // Debounced, so a pan is one request rather than one per frame.
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const update = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        try {
          setViewport(quantizeViewport(viewportToWKT(map.getBounds())));
        } catch {
          /* map torn down mid-debounce */
        }
      }, 500);
    };
    update();
    map.on("moveend zoomend", update);
    return () => {
      clearTimeout(timer);
      map.off("moveend zoomend", update);
    };
  }, [map]);

  const { data, isFetching, isError } = useQuery<{ items: ServiceAreaOutline[] }>({
    // element 0 is the prefix that creating or editing an area invalidates
    queryKey: ["/service-area/", "map-layer", viewport],
    enabled: enabled && !!viewport,
    queryFn: () =>
      apiRequest(
        `/service-area/?per_page=${PER_PAGE}&intersects_polygon=${encodeURIComponent(viewport)}`,
      ),
    staleTime: 30_000,
    placeholderData: (prev) => prev,
  });

  const areas = (data?.items ?? []).filter((a) => a.uuid !== excludeUuid);

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!enabled) return;
    areas.forEach((area) => {
      const ring = parsePolygonWKT(area.geometry);
      if (ring.length === 0) return;
      const polygon = L.polygon(ring, {
        pane: PANE,
        color: SERVICE_AREA_LAYER_COLOR,
        fillColor: SERVICE_AREA_LAYER_COLOR,
        fillOpacity: 0.1,
        weight: 2,
        dashArray: "6 4",
      });
      polygon.bindTooltip(area.name, { sticky: true });
      polygon.on("click", (event: L.LeafletMouseEvent) => {
        const count = countRef.current;
        if (count) showAreaCount(map, queryClient, area, event.latlng, count);
      });
      layer.addLayer(polygon);
    });
    // areas is derived from data and excludeUuid, which are the real inputs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, enabled, excludeUuid]);

  useEffect(() => {
    setPaneInert(map, PANE, !interactive);
  }, [map, interactive, enabled, data]);

  const count = enabled && data ? areas.length : null;
  useEffect(() => {
    onStatus?.({ count, loading: enabled && isFetching, failed: enabled && isError });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [count, enabled, isFetching, isError]);

  return null;
}

/**
 * Opens a popup at the click with the area's name and, once the server
 * answers, how many customers it holds. The count comes from the server so it
 * uses the same containment rule as a service-area row in the customer query.
 */
function showAreaCount(
  map: L.Map,
  queryClient: ReturnType<typeof useQueryClient>,
  area: ServiceAreaOutline,
  at: L.LatLng,
  { query, labels }: AreaCustomerCount,
) {
  const content = document.createElement("div");
  const title = document.createElement("div");
  title.style.fontWeight = "600";
  title.textContent = area.name;
  const line = document.createElement("div");
  line.textContent = labels.counting;
  line.setAttribute("data-testid", "area-customer-count");
  content.append(title, line);
  const popup = L.popup({ closeButton: true }).setLatLng(at).setContent(content).openOn(map);

  queryClient
    .fetchQuery<{ count: number }>({
      queryKey: ["/customer/query", "area-count", area.uuid, query],
      queryFn: () =>
        apiRequest("/customer/query/area-count", {
          method: "POST",
          body: {
            service_area_uuid: area.uuid,
            query: query ? { expression: query, require_coordinates: true } : null,
          },
        }),
      staleTime: 30_000,
    })
    .then(({ count }) => {
      line.textContent = query ? labels.matching(count) : labels.total(count);
    })
    .catch(() => {
      line.textContent = labels.failed;
    })
    .finally(() => popup.update());
}
