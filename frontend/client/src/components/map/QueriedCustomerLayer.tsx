import { useEffect, useMemo, useRef } from "react";
import L from "leaflet";
import { parseCustomerCoordinates } from "@/lib/geo";
import type { Customer } from "@/lib/types";
import { CUSTOMER_PIN_COLOR } from "./CustomerPinLayer";
import { setPaneInert } from "./inertPane";

interface QueriedCustomerLayerProps {
  map: L.Map;
  /** The customers to pin; null hides the layer. */
  customers: Customer[] | null;
  /** False makes the pins click-through, e.g. while a shape is being drawn. */
  interactive?: boolean;
  /** Tooltip for a customer without a company name. */
  fallbackLabel: string;
}

const PANE = "map-queried-customers";
const PIN_SIZE = 12;

/**
 * One pin per customer of a customer query's result. The result is already the
 * whole set (the query route is unpaginated), so it is drawn as is rather than
 * per viewport, and the map fits to it whenever the set changes: a match
 * outside the view would otherwise read as no match.
 */
export function QueriedCustomerLayer({
  map,
  customers,
  interactive = true,
  fallbackLabel,
}: QueriedCustomerLayerProps) {
  const layerRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!map.getPane(PANE)) {
      const pane = map.createPane(PANE);
      // the same level as the viewport customer pins: above polygons, below popups
      pane.style.zIndex = "595";
    }
    if (!layerRef.current) layerRef.current = L.layerGroup().addTo(map);
    return () => {
      layerRef.current?.remove();
      layerRef.current = null;
    };
  }, [map]);

  const pins = useMemo(
    () =>
      (customers ?? []).flatMap((c) => {
        const position = parseCustomerCoordinates(c.coordinates);
        return position ? [{ customer: c, position }] : [];
      }),
    [customers],
  );
  // keyed on the coordinate set, so a refetch with the same answer never
  // re-fits and pulls the map away from where the user panned
  const signature = useMemo(
    () => pins.map((p) => p.position.join(",")).sort().join("|"),
    [pins],
  );

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    layer.clearLayers();
    pins.forEach(({ customer, position }) => {
      const marker = L.marker(position, {
        pane: PANE,
        keyboard: false,
        icon: L.divIcon({
          className: "",
          html: `<div style="width:${PIN_SIZE}px;height:${PIN_SIZE}px;border-radius:9999px;background:${CUSTOMER_PIN_COLOR};opacity:.9;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.4)"></div>`,
          iconSize: [PIN_SIZE, PIN_SIZE],
          iconAnchor: [PIN_SIZE / 2, PIN_SIZE / 2],
        }),
      });
      marker.bindTooltip(customer.company_name || fallbackLabel, { direction: "top" });
      layer.addLayer(marker);
    });
    // fallbackLabel closes over the language; the pins are what change the layer
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pins]);

  useEffect(() => {
    if (pins.length === 0) return;
    map.fitBounds(L.latLngBounds(pins.map((p) => p.position)), {
      padding: [40, 40],
      maxZoom: 16,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, signature]);

  useEffect(() => {
    setPaneInert(map, PANE, !interactive);
  }, [map, interactive, pins]);

  return null;
}
