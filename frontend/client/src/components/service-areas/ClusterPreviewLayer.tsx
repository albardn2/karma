import { useEffect, useRef } from "react";
import L from "leaflet";
import { parsePolygonWKT } from "@/lib/geo";

export interface ClusterPreviewArea {
  index: number;
  geometry: string;
  customer_count: number;
}

export interface ClusterPreviewPoint {
  uuid: string;
  name: string | null;
  lat: number;
  lng: number;
  area_index: number;
}

/**
 * Twelve hues that stay apart from each other and from the map tiles; areas
 * past twelve reuse them, and by then neighbours rarely share a colour.
 */
const PALETTE = [
  "#2563EB", "#DC2626", "#16A34A", "#9333EA", "#EA580C", "#0891B2",
  "#CA8A04", "#DB2777", "#4F46E5", "#65A30D", "#0D9488", "#B45309",
];
export const clusterColor = (index: number) => PALETTE[index % PALETTE.length];

const EXCLUDED_COLOR = "#9CA3AF";
const POINT_PANE = "map-cluster-points";

interface ClusterPreviewLayerProps {
  map: L.Map;
  areas: ClusterPreviewArea[] | null;
  points: ClusterPreviewPoint[] | null;
  /** The label shown on each area, by index (the name it will be created with). */
  labels: Record<number, string>;
  excluded: Set<number>;
  fallbackPointLabel: string;
}

/**
 * The clustering preview: each proposed area filled in its colour and labelled
 * with the name it will get, and every clustered customer as a dot in its
 * area's colour. Read-only and click-through, so the boundary can still be
 * edited underneath it. The map fits to the areas once per new preview, not on
 * every rename.
 */
export function ClusterPreviewLayer({
  map,
  areas,
  points,
  labels,
  excluded,
  fallbackPointLabel,
}: ClusterPreviewLayerProps) {
  const groupRef = useRef<L.LayerGroup | null>(null);
  const fittedRef = useRef<ClusterPreviewArea[] | null>(null);

  useEffect(() => {
    if (!map.getPane(POINT_PANE)) {
      const pane = map.createPane(POINT_PANE);
      pane.style.zIndex = "590"; // above the area fills, below popups
    }
    const group = L.layerGroup().addTo(map);
    groupRef.current = group;
    return () => {
      group.remove();
      groupRef.current = null;
    };
  }, [map]);

  useEffect(() => {
    const group = groupRef.current;
    if (!group) return;
    group.clearLayers();
    if (!areas) return;

    const bounds = L.latLngBounds([]);
    for (const area of areas) {
      const ring = parsePolygonWKT(area.geometry);
      if (ring.length === 0) continue;
      const off = excluded.has(area.index);
      const color = off ? EXCLUDED_COLOR : clusterColor(area.index);
      const polygon = L.polygon(ring, {
        color,
        weight: 2,
        fillColor: color,
        fillOpacity: off ? 0.05 : 0.18,
        dashArray: off ? "6 6" : undefined,
        interactive: false,
      });
      polygon.bindTooltip(
        `${labels[area.index] ?? ""} · ${area.customer_count}`,
        { permanent: true, direction: "center" },
      );
      group.addLayer(polygon);
      bounds.extend(polygon.getBounds());
    }

    for (const point of points ?? []) {
      const off = excluded.has(point.area_index);
      group.addLayer(
        L.circleMarker([point.lat, point.lng], {
          pane: POINT_PANE,
          radius: 4,
          weight: 1,
          color: "#ffffff",
          fillColor: off ? EXCLUDED_COLOR : clusterColor(point.area_index),
          fillOpacity: 0.95,
          interactive: true,
        }).bindTooltip(point.name || fallbackPointLabel),
      );
    }

    if (fittedRef.current !== areas && bounds.isValid()) {
      fittedRef.current = areas;
      map.fitBounds(bounds, { padding: [24, 24] });
    }
  }, [map, areas, points, labels, excluded, fallbackPointLabel]);

  return null;
}
