import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { MapContainer, TileLayer, useMap } from "react-leaflet";
import { useQuery } from "@tanstack/react-query";
import "leaflet/dist/leaflet.css";
import { Users, Shapes } from "lucide-react";
import { L } from "@/components/map/leafletDraw";
import { CustomerPinLayer, CUSTOMER_PIN_COLOR } from "@/components/map/CustomerPinLayer";
import { QueriedCustomerLayer } from "@/components/map/QueriedCustomerLayer";
import {
  ServiceAreaLayer,
  SERVICE_AREA_LAYER_COLOR,
  useAreaCountLabels,
} from "@/components/map/ServiceAreaLayer";
import {
  MapLayerNotice,
  MapLayerToggle,
  MapLayerToggleColumn,
  type MapLayerStatus,
} from "@/components/map/MapLayerToggle";
import { MapRef } from "@/components/map/MapRef";
import { useDrawInteraction } from "@/components/map/inertPane";
import {
  CustomerQueryToolbar,
  blankQueryRoot,
  type QueryGroupDraft,
  type QueryNodePayload,
} from "@/components/customers/CustomerQueryToolbar";
import { parsePolygonWKT, polygonToWKT } from "@/lib/geo";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import type { CustomerPage } from "@/lib/types";

// Fix for default markers
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

interface ServiceAreaDrawMapProps {
  onGeometryChange: (geometry: string) => void;
  initialGeometry?: string;
  /**
   * The area being EDITED. It is already on the map as the editable polygon, so
   * excluding it from the reference overlay stops it being drawn twice (the
   * amber reference sitting under your own indigo shape reads as a bug).
   */
  excludeServiceAreaUuid?: string;
  /** Told the applied customer query (null when cleared), for callers that act on it. */
  onQueryChange?: (expression: QueryNodePayload | null) => void;
  /** Extra layers drawn on this map, e.g. the clustering preview. */
  renderOverlay?: (map: L.Map) => ReactNode;
}

const NO_STATUS: MapLayerStatus = { count: null, loading: false, failed: false };

function DrawControl({
  onGeometryChange,
  initialGeometry,
}: Pick<ServiceAreaDrawMapProps, "onGeometryChange" | "initialGeometry">) {
  const { t } = useLanguage();
  const map = useMap();
  const drawnItemsRef = useRef<L.FeatureGroup>(new L.FeatureGroup());
  const drawControlRef = useRef<any>(null);
  const initializedRef = useRef<boolean>(false);

  useEffect(() => {
    const initializeDrawControl = () => {
      // Prevent double initialization
      if (initializedRef.current) return;
      initializedRef.current = true;

      const drawnItems = drawnItemsRef.current;
      map.addLayer(drawnItems);

      // Remove existing draw control if it exists
      if (drawControlRef.current) {
        map.removeControl(drawControlRef.current);
      }

      const drawControl = new L.Control.Draw({
        edit: {
          featureGroup: drawnItems,
          edit: {},
          remove: true
        },
        draw: {
          rectangle: false,
          circle: false,
          circlemarker: false,
          marker: false,
          polyline: false,
          polygon: {
            allowIntersection: false,
            showArea: true,
            drawError: {
              color: '#e1e100',
              message: t('serviceAreas.drawError')
            },
            shapeOptions: {
              color: '#5469D4',
              fillOpacity: 0.3
            }
          }
        }
      });

      drawControlRef.current = drawControl;
      map.addControl(drawControl);

      // Load initial geometry if provided
      if (initialGeometry && drawnItems.getLayers().length === 0) {
        try {
          const coords = parsePolygonWKT(initialGeometry);
          if (coords.length > 0) {
            const polygon = L.polygon(coords, {
              color: '#5469D4',
              fillOpacity: 0.3
            });
            drawnItems.addLayer(polygon);
            map.fitBounds(polygon.getBounds());
          }
        } catch (error) {
          console.error('Error loading initial geometry:', error);
        }
      }

      // Handle drawing events with proper event names
      const handleDrawCreated = (event: any) => {
        console.log('Draw created event:', event);
        const layer = event.layer;
        
        // Remove existing polygons (only allow one)
        drawnItems.clearLayers();
        drawnItems.addLayer(layer);
        
        if (layer instanceof L.Polygon) {
          const wkt = polygonToWKT(layer);
          console.log('New polygon created with WKT:', wkt);
          onGeometryChange(wkt);
        }
      };

      const handleDrawEdited = (event: any) => {
        console.log('Draw edited event:', event);
        const layers = event.layers;
        
        // Get the first edited polygon and update geometry
        layers.eachLayer((layer: L.Layer) => {
          console.log('Edited layer:', layer);
          if (layer instanceof L.Polygon) {
            const wkt = polygonToWKT(layer);
            console.log('Generated WKT from edited polygon:', wkt);
            onGeometryChange(wkt);
          }
        });
        
        // Also check if we need to update from the drawn items
        if (layers.getLayers().length === 0) {
          drawnItems.eachLayer((layer: L.Layer) => {
            if (layer instanceof L.Polygon) {
              const wkt = polygonToWKT(layer);
              console.log('Generated WKT from drawn items:', wkt);
              onGeometryChange(wkt);
            }
          });
        }
      };

      const handleDrawDeleted = () => {
        onGeometryChange('');
      };

      // leaflet-draw fires draw:edited ONLY from its own in-map "Save" link, so
      // dragging a vertex never reached onGeometryChange: the page's Save button
      // then wrote the ORIGINAL ring and reported success, silently discarding
      // the reshape. Sync on the live edit events too, so the geometry we hold
      // always matches the shape on screen no matter how the session ends.
      const syncFromDrawnItems = () => {
        const layers = drawnItems.getLayers();
        if (layers.length === 0) {
          onGeometryChange('');
          return;
        }
        for (const layer of layers) {
          if (layer instanceof L.Polygon) {
            onGeometryChange(polygonToWKT(layer));
            return;
          }
        }
      };
      const LIVE_EDIT_EVENTS =
        'draw:editvertex draw:editmove draw:editresize draw:editstop draw:deletestop';

      map.on('draw:created', handleDrawCreated);
      map.on('draw:edited', handleDrawEdited);
      map.on('draw:deleted', handleDrawDeleted);
      map.on(LIVE_EDIT_EVENTS, syncFromDrawnItems);

      return () => {
        if (drawControlRef.current) {
          map.removeControl(drawControlRef.current);
          drawControlRef.current = null;
        }
        map.removeLayer(drawnItems);
        map.off('draw:created', handleDrawCreated);
        map.off('draw:edited', handleDrawEdited);
        map.off('draw:deleted', handleDrawDeleted);
        map.off(LIVE_EDIT_EVENTS, syncFromDrawnItems);
        initializedRef.current = false;
      };
    };

    initializeDrawControl();
  }, [map, onGeometryChange, initialGeometry]);

  return null;
}

/**
 * The customer query toolbar's applied query, run against customers that have
 * a location. Owns the toolbar's draft too, so the draft survives the toolbar
 * collapsing.
 */
function useMapCustomerQuery() {
  const { t } = useLanguage();
  const { toast } = useToast();
  const [root, setRoot] = useState<QueryGroupDraft>(() => blankQueryRoot());
  const [expression, setExpression] = useState<QueryNodePayload | null>(null);

  const { data: categories = [] } = useQuery<string[]>({ queryKey: ["/customer/categories"] });

  const result = useQuery<CustomerPage>({
    // the same key the customers page uses for its map, so the two share a cache entry
    queryKey: ["/customer/query", expression, "map"],
    queryFn: () =>
      apiRequest("/customer/query", {
        method: "POST",
        body: { expression, require_coordinates: true },
      }),
    enabled: !!expression,
    retry: false, // a 400 (e.g. an unknown service area) will not heal on retry
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (!result.error) return;
    toast({
      title: t("customers.queryFailed"),
      description: apiErrorMessage(result.error, t("customers.queryFailed")),
      variant: "destructive",
    });
  }, [result.error, toast, t]);

  return { root, setRoot, expression, setExpression, categories, result };
}

/**
 * The drawing surface for a service area, with two read-only reference layers:
 * customers and the areas that already exist. Customers are either everyone in
 * view or, once a customer query is applied, exactly the query's matches.
 */
export function ServiceAreaDrawMap({
  onGeometryChange,
  initialGeometry = "",
  excludeServiceAreaUuid,
  onQueryChange,
  renderOverlay,
}: ServiceAreaDrawMapProps) {
  const { t } = useLanguage();
  const [map, setMap] = useState<L.Map | null>(null);
  const drawing = useDrawInteraction(map);
  const [showCustomers, setShowCustomers] = useState(false);
  const [showAreas, setShowAreas] = useState(false);
  const [pinStatus, setPinStatus] = useState<MapLayerStatus>(NO_STATUS);
  const [areaStatus, setAreaStatus] = useState<MapLayerStatus>(NO_STATUS);
  const query = useMapCustomerQuery();
  const areaCountLabels = useAreaCountLabels();

  const queryActive = !!query.expression;
  const matches = query.result.data?.customers ?? null;

  const applyQuery = useCallback(
    (expression: QueryNodePayload) => {
      query.setExpression(expression);
      setShowCustomers(true);
      onQueryChange?.(expression);
    },
    [query, onQueryChange],
  );

  const customerStatus: MapLayerStatus = queryActive
    ? {
        count: matches ? matches.length : null,
        loading: query.result.isFetching,
        failed: query.result.isError,
      }
    : pinStatus;

  return (
    <div className="flex flex-col gap-3">
      <CustomerQueryToolbar
        categories={query.categories}
        active={queryActive}
        matchCount={queryActive && matches ? matches.length : null}
        loading={query.result.isFetching}
        root={query.root}
        onRootChange={query.setRoot}
        onApply={applyQuery}
        onClear={() => {
          query.setExpression(null);
          onQueryChange?.(null);
        }}
      />

      {/* z-0 makes this a stacking context: the toggle column is a SIBLING of
          MapContainer, so MapContainer's own z-0 does not contain it and its
          z-[1000] would otherwise paint over the mobile nav drawer (z-50). The
          height lives here so the toolbar above it never squeezes the map. */}
      <div
        dir="ltr"
        className="relative z-0 h-[calc(100vh-14rem)] min-h-[460px] border rounded-lg overflow-hidden"
      >
        <MapContainer
          center={[33.5138, 36.2765]} // Default to Damascus, Syria
          zoom={10}
          style={{ height: '100%', width: '100%' }}
          className="z-0"
        >
          <TileLayer
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          />
          <MapRef onMap={setMap} />
          <DrawControl onGeometryChange={onGeometryChange} initialGeometry={initialGeometry} />
        </MapContainer>

        {map && (
          <>
            <ServiceAreaLayer
              map={map}
              enabled={showAreas}
              interactive={!drawing}
              excludeUuid={excludeServiceAreaUuid}
              onStatus={setAreaStatus}
              customerCount={{ query: query.expression, labels: areaCountLabels }}
            />
            <CustomerPinLayer
              map={map}
              enabled={showCustomers && !queryActive}
              interactive={!drawing}
              labels={{
                one: t("serviceAreas.overlayCustomer"),
                many: (count) => t("serviceAreas.overlayCustomersHere", { count }),
              }}
              onStatus={setPinStatus}
            />
            <QueriedCustomerLayer
              map={map}
              customers={showCustomers && queryActive ? matches : null}
              interactive={!drawing}
              fallbackLabel={t("serviceAreas.overlayCustomer")}
            />
            {renderOverlay?.(map)}
          </>
        )}

        <MapLayerToggleColumn>
          <MapLayerToggle
            pressed={showCustomers}
            onToggle={() => setShowCustomers((v) => !v)}
            color={CUSTOMER_PIN_COLOR}
            icon={<Users className="h-3.5 w-3.5" />}
            label={
              queryActive ? t("serviceAreas.toggleQueriedCustomers") : t("serviceAreas.toggleCustomers")
            }
            title={
              queryActive
                ? t("serviceAreas.toggleQueriedCustomersHint")
                : t("serviceAreas.toggleCustomersHint")
            }
            count={customerStatus.count}
            testId="toggle-customer-pins"
          />
          <MapLayerToggle
            pressed={showAreas}
            onToggle={() => setShowAreas((v) => !v)}
            color={SERVICE_AREA_LAYER_COLOR}
            icon={<Shapes className="h-3.5 w-3.5" />}
            label={t("serviceAreas.toggleAreas")}
            title={t("serviceAreas.toggleAreasHint")}
            count={areaStatus.count}
            testId="toggle-existing-areas"
          />
          <MapLayerNotice
            loading={(showCustomers && customerStatus.loading) || areaStatus.loading}
            failed={(showCustomers && customerStatus.failed) || areaStatus.failed}
            loadingLabel={t("common.loading")}
            failedLabel={t("serviceAreas.overlayLoadFailed")}
          />
        </MapLayerToggleColumn>
      </div>
    </div>
  );
}
