import { useEffect, useRef, useState, useMemo, useCallback } from "react";
import { MapContainer, TileLayer, Marker, Popup, useMap, useMapEvents } from "react-leaflet";
import { LatLngBounds, Map as LeafletMap } from "leaflet";
import { Shapes } from "lucide-react";
import { Customer } from "@/lib/types";
import { parseCustomerCoordinates } from "@/lib/geo";
import { useLanguage } from "@/contexts/LanguageContext";
import "leaflet/dist/leaflet.css";
import { MapLayerNotice, MapLayerToggle, MapLayerToggleColumn, type MapLayerStatus } from "./MapLayerToggle";
import { MapRef } from "./MapRef";
import { ServiceAreaLayer, SERVICE_AREA_LAYER_COLOR, useAreaCountLabels } from "./ServiceAreaLayer";
import type { QueryNodePayload } from "@/components/customers/CustomerQueryToolbar";

// Fix for default markers in react-leaflet
import L from "leaflet";

// Import marker images
import markerIcon from "leaflet/dist/images/marker-icon.png";
import markerShadow from "leaflet/dist/images/marker-shadow.png";
import markerIconRetina from "leaflet/dist/images/marker-icon-2x.png";

// Fix default marker icons
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: markerIconRetina,
  iconUrl: markerIcon,
  shadowUrl: markerShadow,
});

// Create custom branded icon
const DefaultIcon = L.divIcon({
  html: `<svg width="25" height="41" viewBox="0 0 25 41" xmlns="http://www.w3.org/2000/svg">
    <path d="M12.5 0C5.596 0 0 5.596 0 12.5c0 12.5 12.5 28.5 12.5 28.5s12.5-16 12.5-28.5C25 5.596 19.404 0 12.5 0z" fill="#5469D4"/>
    <circle cx="12.5" cy="12.5" r="6" fill="white"/>
  </svg>`,
  className: 'custom-div-icon',
  iconSize: [25, 41],
  iconAnchor: [12, 41],
  popupAnchor: [1, -34],
});

interface CustomerMapProps {
  customers: Customer[];
  onBoundsChange: (wktPolygon: string) => void;
  center?: [number, number];
  zoom?: number;
  /** fit the viewport to the pins whenever the SET of them changes — the query
   *  toolbar's matches can sit anywhere, and a match the viewport hides would
   *  read as "no results" */
  fitToCustomers?: boolean;
  /** The applied customer query, which a clicked service area counts against. */
  customerQuery?: QueryNodePayload | null;
}

function FitToCustomers({ customers, enabled }: { customers: Customer[]; enabled: boolean }) {
  const map = useMap();
  // keyed on the coordinate SET so panning (which changes nothing) never
  // re-fits and yanks the map back while the user is exploring the results
  const signature = useMemo(
    () => customers.map((c) => String(c.coordinates)).sort().join("|"),
    [customers],
  );
  useEffect(() => {
    if (!enabled) return;
    const points = customers
      .map((c) => parseCustomerCoordinates(c.coordinates))
      .filter((p): p is [number, number] => p !== null);
    if (points.length === 0) return;
    map.fitBounds(new LatLngBounds(points), { padding: [40, 40], maxZoom: 16 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, signature, enabled]);
  return null;
}

// Component to handle map events
function MapEventHandler({ onBoundsChange }: { onBoundsChange: (wktPolygon: string) => void }) {
  const map = useMapEvents({
    moveend: () => {
      try {
        if (map && map.getBounds) {
          const bounds = map.getBounds();
          const wktPolygon = boundsToWKT(bounds);
          onBoundsChange(wktPolygon);
        }
      } catch (error) {
        console.warn('Map moveend error:', error);
      }
    },
    zoomend: () => {
      try {
        if (map && map.getBounds) {
          const bounds = map.getBounds();
          const wktPolygon = boundsToWKT(bounds);
          onBoundsChange(wktPolygon);
        }
      } catch (error) {
        console.warn('Map zoomend error:', error);
      }
    },
  });

  return null;
}

// Convert map bounds to WKT polygon string
function boundsToWKT(bounds: LatLngBounds): string {
  const sw = bounds.getSouthWest();
  const ne = bounds.getNorthEast();
  const nw = bounds.getNorthWest();
  const se = bounds.getSouthEast();
  
  return `POLYGON((${sw.lng} ${sw.lat}, ${nw.lng} ${nw.lat}, ${ne.lng} ${ne.lat}, ${se.lng} ${se.lat}, ${sw.lng} ${sw.lat}))`;
}

// Separate markers component to prevent map re-rendering
function CustomerMarkers({ customers }: { customers: Customer[] }) {
  const customersWithCoordinates = useMemo(() => {
    return customers.filter(customer => {
      const coords = parseCustomerCoordinates(customer.coordinates);
      return coords !== null;
    });
  }, [customers]);

  return (
    <>
      {customersWithCoordinates.map((customer) => {
        const coords = parseCustomerCoordinates(customer.coordinates);
        if (!coords) return null;
        
        return (
          <Marker key={customer.uuid} position={coords} icon={DefaultIcon}>
            <Popup>
              <div className="p-2">
                <h3 className="font-semibold text-gray-900">{customer.company_name}</h3>
                <p className="text-sm text-gray-600">{customer.full_name}</p>
                <p className="text-sm text-gray-600">{customer.phone_number}</p>
                {customer.email_address && (
                  <p className="text-sm text-gray-600">{customer.email_address}</p>
                )}
                <p className="text-xs text-gray-500 mt-1">{customer.full_address}</p>
              </div>
            </Popup>
          </Marker>
        );
      })}
    </>
  );
}

export function CustomerMap({ customers, onBoundsChange, center = [33.5138, 36.2765], zoom = 10, fitToCustomers = false, customerQuery = null }: CustomerMapProps) {
  const { t } = useLanguage();
  const areaCountLabels = useAreaCountLabels();
  const mapRef = useRef<LeafletMap>(null);
  const [isInitialized, setIsInitialized] = useState(false);
  const [map, setMap] = useState<LeafletMap | null>(null);
  const [showAreas, setShowAreas] = useState(false);
  const [areaStatus, setAreaStatus] = useState<MapLayerStatus>({
    count: null,
    loading: false,
    failed: false,
  });
  
  // Stable map configuration - these never change to prevent re-renders
  const mapConfig = useMemo(() => ({
    center,
    zoom,
    style: { height: "100%", width: "100%" }
  }), []); // Empty dependency array - never changes

  // Initialize bounds change on first load only
  useEffect(() => {
    if (!isInitialized && mapRef.current) {
      const timer = setTimeout(() => {
        if (mapRef.current) {
          const bounds = mapRef.current.getBounds();
          const wktPolygon = boundsToWKT(bounds);
          onBoundsChange(wktPolygon);
          setIsInitialized(true);
        }
      }, 500); // Increased delay to ensure map is fully loaded
      return () => clearTimeout(timer);
    }
  }, [isInitialized, onBoundsChange]);

  return (
    // z-0 contains the toggle column's z-[1000] so it never paints over the nav drawer
    <div className="relative z-0 h-full w-full" dir="ltr">
      <MapContainer
        {...mapConfig}
        ref={mapRef}
        scrollWheelZoom={true}
        doubleClickZoom={true}
        dragging={true}
        zoomControl={true}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        
        <MapEventHandler onBoundsChange={onBoundsChange} />
        <FitToCustomers customers={customers} enabled={fitToCustomers} />
        <CustomerMarkers customers={customers} />
        <MapRef onMap={setMap} />
      </MapContainer>

      {map && (
        <ServiceAreaLayer
          map={map}
          enabled={showAreas}
          onStatus={setAreaStatus}
          customerCount={{ query: customerQuery, labels: areaCountLabels }}
        />
      )}

      <MapLayerToggleColumn>
        <MapLayerToggle
          pressed={showAreas}
          onToggle={() => setShowAreas((v) => !v)}
          color={SERVICE_AREA_LAYER_COLOR}
          icon={<Shapes className="h-3.5 w-3.5" />}
          label={t("customers.toggleServiceAreas")}
          title={t("customers.toggleServiceAreasHint")}
          count={areaStatus.count}
          testId="toggle-service-areas"
        />
        <MapLayerNotice
          loading={areaStatus.loading}
          failed={areaStatus.failed}
          loadingLabel={t("common.loading")}
          failedLabel={t("customers.serviceAreasLoadFailed")}
        />
      </MapLayerToggleColumn>
    </div>
  );
}