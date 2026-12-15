import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import L from "leaflet";
import { apiRequest } from "@/lib/queryClient";
import { parsePolygonWKT, quantizeViewport, viewportToWKT } from "@/lib/geo";
import { setPaneInert } from "./inertPane";
import type { MapLayerStatus } from "./MapLayerToggle";

export const SERVICE_AREA_LAYER_COLOR = "#D97706"; // amber

interface ServiceAreaOutline {
  uuid: string;
  name: string;
  geometry: string;
}

interface ServiceAreaLayerProps {
  map: L.Map;
  enabled: boolean;
  /** False makes the outlines click-through, e.g. while a shape is being drawn. */
  interactive?: boolean;
  /** An area already on the map in another form, such as the one being edited. */
  excludeUuid?: string;
  onStatus?: (status: MapLayerStatus) => void;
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
}: ServiceAreaLayerProps) {
  const [viewport, setViewport] = useState<string>("");
  const layerRef = useRef<L.LayerGroup | null>(null);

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
