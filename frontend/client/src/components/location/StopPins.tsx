import { useMemo, useState } from "react";
import { CircleMarker, Marker, Polyline, Tooltip } from "react-leaflet";
import L from "leaflet";
import { useLanguage } from "@/contexts/LanguageContext";
import { BAND_STYLE, metres, type CheckBand } from "@/lib/stopLocationChecks";

/** A trip stop as /trip/<uuid>/activity lists it. */
export interface MapStopPin {
  uuid: string;
  index: number | null;
  customer_name: string | null;
  status: string;
  // "lat,lon"
  coordinates: string | null;
  // the stop's location check, when the viewer may see it
  band?: CheckBand;
  distance_m?: number | null;
  // "lat,lon" of the driver position the distance was measured from
  measured_from?: string | null;
}

// a stop without a location check (or a viewer who may not see one)
const DEFAULT_PIN = "#dc2626";
const MEASURE_LINE = "#111827";

function parseLatLon(value: string | null | undefined): [number, number] | null {
  const [lat, lon] = (value || "").split(",").map(Number);
  return Number.isFinite(lat) && Number.isFinite(lon) ? [lat, lon] : null;
}

function distanceLabelIcon(text: string) {
  return L.divIcon({
    className: "",
    html: `<span style="background:#fff;border:1px solid #d1d5db;border-radius:6px;padding:1px 6px;font-size:11px;font-weight:600;white-space:nowrap;box-shadow:0 1px 2px rgba(0,0,0,.15)">${text}</span>`,
    iconSize: undefined,
    // above and right of the midpoint, so the label does not cover the line
    iconAnchor: [-4, 26],
  });
}

/**
 * Circles at a trip's stops, for drawing over its GPS trace, colored by the
 * stop's location check. A stop the trip never reached (cancelled) is a hollow ring.
 */
export function StopPins({ stops }: { stops: MapStopPin[] }) {
  const { t, te } = useLanguage();
  // the pin under the pointer (or last tapped): its distance line is drawn
  const [focused, setFocused] = useState<string | null>(null);
  const pins = useMemo(
    () =>
      stops.flatMap((stop) => {
        const at = parseLatLon(stop.coordinates);
        return at ? [{ stop, at, measuredFrom: parseLatLon(stop.measured_from) }] : [];
      }),
    [stops]
  );
  const focus = pins.find((p) => p.stop.uuid === focused && p.measuredFrom);

  return (
    <>
      {pins.map(({ stop, at, measuredFrom }) => {
        const reached = stop.status !== "cancelled";
        // open the tooltip away from the distance line, so it does not hide it
        const below = !!measuredFrom && measuredFrom[0] > at[0];
        const color = stop.band ? BAND_STYLE[stop.band].pin : DEFAULT_PIN;
        return (
          <CircleMarker
            key={stop.uuid}
            center={at}
            radius={7}
            pathOptions={{ color, weight: 2, fillColor: color, fillOpacity: reached ? 0.85 : 0 }}
            eventHandlers={{
              mouseover: () => setFocused(stop.uuid),
              mouseout: () => setFocused((cur) => (cur === stop.uuid ? null : cur)),
              click: () => setFocused(stop.uuid),
            }}
          >
            <Tooltip direction={below ? "bottom" : "top"} offset={below ? [0, 6] : [0, -6]}>
              <div className="text-xs">
                <div className="font-semibold">
                  {stop.index !== null ? `${stop.index + 1}. ` : ""}
                  {stop.customer_name ?? "—"}
                </div>
                <div>{te(stop.status)}</div>
                {stop.band && <div>{t(`trips.locBand.${stop.band}`)}</div>}
              </div>
            </Tooltip>
          </CircleMarker>
        );
      })}
      {focus && focus.measuredFrom && <DistanceLine from={focus.at} to={focus.measuredFrom} distance={focus.stop.distance_m ?? null} />}
    </>
  );
}

/** A dashed line from a stop to where its distance was measured from, labeled
 * with the distance at its midpoint. */
function DistanceLine({ from, to, distance }: { from: [number, number]; to: [number, number]; distance: number | null }) {
  const mid: [number, number] = [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2];
  return (
    <>
      <Polyline
        positions={[from, to]}
        interactive={false}
        pathOptions={{ color: MEASURE_LINE, weight: 2, dashArray: "6 6" }}
      />
      <CircleMarker
        center={to}
        radius={4}
        interactive={false}
        pathOptions={{ color: MEASURE_LINE, weight: 2, fillColor: "#fff", fillOpacity: 1 }}
      />
      <Marker position={mid} icon={distanceLabelIcon(metres(distance))} interactive={false} />
    </>
  );
}

/** What the pin colors mean, for under the map. */
export function StopPinsLegend() {
  const { t } = useLanguage();
  const bands: CheckBand[] = ["at_stop", "near", "far", "no_location"];
  return (
    <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-gray-600" data-testid="stop-pins-legend">
      <span>{t("trips.stopPinsLegend")}</span>
      {bands.map((band) => (
        <span key={band} className="flex items-center gap-1.5">
          <span className="inline-block h-3 w-3 rounded-full" style={{ background: BAND_STYLE[band].pin }} />
          {t(`trips.locBand.${band}`)}
        </span>
      ))}
      <span className="flex items-center gap-1.5">
        <span className="inline-block h-3 w-3 rounded-full border-2" style={{ borderColor: DEFAULT_PIN }} />
        {t("trips.stopPinsNotReached")}
      </span>
    </div>
  );
}
