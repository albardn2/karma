import { useState, useCallback, useRef, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "wouter";
import { AppLayout } from "@/components/layout/AppLayout";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Trash2, List, Map, BarChart3 } from "lucide-react";
import { AddCustomerDialog } from "@/components/customers/AddCustomerDialog";
import { CustomerFiltersComponent, type CustomerFilters } from "@/components/customers/CustomerFilters";
import { CustomersAnalytics } from "@/components/customers/CustomersAnalytics";
import { CustomerMap } from "@/components/map/CustomerMap";
import {
  CustomerQueryToolbar,
  blankQueryRoot,
  type QueryGroupDraft,
  type QueryNodePayload,
} from "@/components/customers/CustomerQueryToolbar";
import { useToast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";
import { useTagCatalog } from "@/lib/tagCatalog";
import type { Customer, CustomerPage } from "@/lib/types";

export default function Customers() {
  const { t, te } = useLanguage();
  const { labelFor } = useTagCatalog();
  const [, setLocation] = useLocation();
  const [viewMode, setViewMode] = useState<'list' | 'map' | 'analytics'>('list');
  const [filters, setFilters] = useState<CustomerFilters>({
    page: 1,
    per_page: 20,
  });
  const throttleRef = useRef<NodeJS.Timeout | null>(null);

  const { toast } = useToast();
  const queryClient = useQueryClient();

  // Build query params for API call
  const buildApiUrl = (baseFilters: CustomerFilters) => {
    const params = new URLSearchParams();
    
    Object.entries(baseFilters).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        params.append(key, value.toString());
      }
    });
    
    return `/customer/?${params.toString()}`;
  };

  // Separate state for map customers
  const [mapFilters, setMapFilters] = useState<CustomerFilters>({
    per_page: 100, // Get more customers for map view
  });

  // The query toolbar's applied rows; null means no query. One customer query,
  // honoured by whichever view is active: while it is set it OWNS the surface —
  // the list's paginated GET and the map's bounds fetch both stand down and the
  // results become the answer instead.
  const [customerQuery, setCustomerQuery] = useState<QueryNodePayload | null>(null);
  // the drafted rows live here, not in the toolbar: the toolbar unmounts on
  // every view switch, and the applied query must stay visible and editable
  const [queryRoot, setQueryRoot] = useState<QueryGroupDraft>(() => blankQueryRoot());

  // Fetch customers for list view with filters - ONLY when in list mode
  const { data: customersData, isLoading } = useQuery<CustomerPage>({
    queryKey: ["/customer/list", filters, viewMode], // Include viewMode in key
    queryFn: async () => {
      if (viewMode !== 'list') return { customers: [], pages: 0, total: 0 }; // Safety check
      const url = buildApiUrl(filters);
      console.log('Fetching customers for list view:', url);
      return await apiRequest(url);
    },
    enabled: viewMode === 'list' && !customerQuery, // paginated GET; the query owns the list when active
    staleTime: 0, // Always fetch fresh data
    gcTime: 0, // Don't cache data
    refetchOnMount: true,
    refetchOnWindowFocus: false,
  });

  // Fetch customers for map view with bounds - ONLY when in map mode
  const { data: mapCustomersData, isLoading: isMapLoading } = useQuery<CustomerPage>({
    queryKey: ["/customer/map", mapFilters, viewMode], // Include viewMode in key
    queryFn: async () => {
      if (viewMode !== 'map') return { customers: [], pages: 0, total: 0 }; // Safety check
      const url = buildApiUrl(mapFilters);
      console.log('Fetching customers for map view:', url);
      return await apiRequest(url);
    },
    enabled: viewMode === 'map' && !customerQuery, // viewport mode only
    staleTime: 0, // Always fetch fresh data
    gcTime: 0, // Don't cache data
    refetchOnMount: true,
    refetchOnWindowFocus: false,
  });

  // Evaluate the applied toolbar query server-side
  const {
    data: queryCustomersData,
    isLoading: isQueryLoading,
    error: queryError,
  } = useQuery<CustomerPage>({
    queryKey: ["/customer/query", customerQuery, viewMode],
    // the map needs pins, so it queries customers that have a location; the
    // list has no such need and queries everyone (viewMode is in the key, so
    // switching views re-runs against the right pool)
    queryFn: () => apiRequest("/customer/query", {
      method: "POST",
      body: { expression: customerQuery, require_coordinates: viewMode === 'map' },
    }),
    enabled: viewMode !== 'analytics' && !!customerQuery,
    staleTime: 0,
    gcTime: 0,
    retry: false, // a 400 (e.g. unknown service area) will not heal on retry
    refetchOnWindowFocus: false,
  });

  // surface a failed query instead of leaving stale pins under a wrong count
  useEffect(() => {
    if (queryError) {
      toast({
        title: t('customers.queryFailed'),
        description: apiErrorMessage(queryError, t('customers.queryFailed')),
        variant: "destructive",
      });
    }
  }, [queryError, toast, t]);

  // Fetch customer categories
  const { data: categories } = useQuery<string[]>({
    queryKey: ["/customer/categories"],
  });

  // Handle filter changes
  const handleFiltersChange = (newFilters: CustomerFilters) => {
    setFilters({ ...newFilters, page: 1 });
    
    // If in map view, also update map filters to reflect the new filters
    if (viewMode === 'map') {
      const mapNewFilters = { ...newFilters, per_page: 100 };
      delete mapNewFilters.page; // Remove pagination for map
      setMapFilters(prev => ({ ...mapNewFilters, within_polygon: prev.within_polygon }));
    }
  };

  const handleClearFilters = () => {
    setFilters({ page: 1, per_page: 20 });
    
    // If in map view, also clear map filters but keep polygon
    if (viewMode === 'map') {
      setMapFilters(prev => ({ per_page: 100, within_polygon: prev.within_polygon }));
    }
  };

  // Throttled customer API request handler for map bounds changes
  const handleMapBoundsChange = useCallback((wktPolygon: string) => {
    if (throttleRef.current) {
      clearTimeout(throttleRef.current);
    }
    
    throttleRef.current = setTimeout(() => {
      setMapFilters(prev => ({
        ...prev,
        within_polygon: wktPolygon,
      }));
    }, 1000); // 1 second throttle for API calls
  }, []);

  // Track view mode changes for map remounting
  const [mapKey, setMapKey] = useState(0);

  // Trigger initial map load when switching to map view
  const handleViewModeChange = (mode: 'list' | 'map' | 'analytics') => {
    console.log(`Switching to ${mode} view`);

    // Analytics owns its own queries and filters: don't clear the cache (that
    // would wipe its charts) and don't run the list reset below.
    if (mode === 'analytics') {
      setViewMode(mode);
      return;
    }

    // Immediately set view mode to stop all queries
    setViewMode(mode);

    // Clear all cached data completely
    queryClient.clear();
    queryClient.removeQueries();

    if (mode === 'map') {
      // Inherit current list filters for map view
      const inheritedFilters = { ...filters, per_page: 100 };
      delete inheritedFilters.page; // Remove pagination for map
      setMapFilters(inheritedFilters);
      setMapKey(prev => prev + 1);
      console.log('Map view: inherited filters from list view', inheritedFilters);
    } else {
      // Reset list state
      setFilters({ per_page: 12 });
      console.log('List view: cleared all data and reset filters');
    }
  };

  // Create completely isolated data states - no cross-talk
  const [displayCustomers, setDisplayCustomers] = useState<Customer[]>([]);
  const [displayCount, setDisplayCount] = useState<number>(0);
  const [displayText, setDisplayText] = useState<string>("");

  // Update display data based on current view and fresh API data
  useEffect(() => {
    if (viewMode === 'list') {
      const queryActive = !!customerQuery;
      if (queryActive) {
        const matched = queryCustomersData?.customers || [];
        setDisplayCustomers(matched);
        setDisplayCount(matched.length);
        setDisplayText(isQueryLoading ? t('customers.queryRunning') : t('customers.queryMatches', { count: matched.length }));
      } else {
        const listCustomers = customersData?.customers || [];
        setDisplayCustomers(listCustomers);
        setDisplayCount(listCustomers.length);
        setDisplayText(isLoading ? t('customers.loadingCustomers') : t('customers.countOnPage', { count: listCustomers.length }));
      }
    } else if (viewMode === 'map') {
      const queryActive = !!customerQuery;
      const mapCustomers = (queryActive ? queryCustomersData?.customers : mapCustomersData?.customers) || [];
      setDisplayCustomers(mapCustomers);
      setDisplayCount(mapCustomers.length);
      setDisplayText(
        queryActive
          ? (isQueryLoading ? t('customers.queryRunning') : t('customers.queryMatches', { count: mapCustomers.length }))
          : (isMapLoading ? t('customers.loadingCustomersInArea') : t('customers.countInArea', { count: mapCustomers.length }))
      );
    }
  }, [viewMode, customersData, mapCustomersData, queryCustomersData, customerQuery, isLoading, isMapLoading, isQueryLoading, t]);

  // Reset display immediately when view changes
  useEffect(() => {
    setDisplayCustomers([]);
    setDisplayCount(0);
    setDisplayText(viewMode === 'list' ? t('customers.loadingCustomers') : t('customers.loadingCustomersInArea'));
  }, [viewMode, t]);

  // Delete customer mutation
  const deleteCustomerMutation = useMutation({
    mutationFn: async (uuid: string) => {
      await apiRequest(`/customer/${uuid}`, { method: "DELETE" });
    },
    onSuccess: () => {
      // Invalidate all customer queries to refresh the list
      queryClient.invalidateQueries({ 
        predicate: (query) => {
          const queryKey = query.queryKey[0] as string;
          return queryKey.includes("/customer");
        }
      });
      
      // Also refetch any active queries immediately
      queryClient.refetchQueries({
        predicate: (query) => {
          const queryKey = query.queryKey[0] as string;
          return queryKey.includes("/customer");
        }
      });
      
      toast({
        title: t('common.success'),
        description: t('customers.deleteSuccess'),
      });
    },
    onError: (error: any) => {
      toast({
        title: t('common.error'),
        description: error.message || t('customers.deleteFailed'),
        variant: "destructive",
      });
    },
  });

  const handleDeleteCustomer = (uuid: string, companyName: string) => {
    if (confirm(t('customers.deleteConfirm', { name: companyName }))) {
      deleteCustomerMutation.mutate(uuid);
    }
  };

  if (isLoading && viewMode === 'list') {
    return (
      <AppLayout>
        <div className="flex-1 p-6">
          <div className="animate-pulse space-y-6">
            <div className="flex justify-between items-center">
              <div className="h-8 bg-gray-200 rounded w-1/4"></div>
              <div className="h-10 bg-gray-200 rounded w-32"></div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {[...Array(6)].map((_, i) => (
                <div key={i} className="h-48 bg-gray-200 rounded-xl"></div>
              ))}
            </div>
          </div>
        </div>
      </AppLayout>
    );
  }

  return (
    <AppLayout>
      <div className="flex-1 overflow-auto p-4 lg:p-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between mb-6">
          <div>
            <h2 className="text-2xl font-bold text-gray-900">{t('nav.customers')}</h2>
          </div>
          <AddCustomerDialog categories={categories || []} />
        </div>

        {/* Total Customers Banner (list/map views only) */}
        {viewMode !== 'analytics' && (displayCount > 0 || isLoading || isMapLoading || isQueryLoading || !!customerQuery) ? (
          <div className="mb-6">
            <div className="bg-gradient-to-r from-indigo-50 to-purple-50 border border-indigo-200 rounded-lg px-4 py-3">
              <div className="flex items-center">
                <div className="w-3 h-3 bg-indigo-500 rounded-full me-3"></div>
                <span className="text-sm font-medium text-indigo-900">
                  {displayText}
                </span>
              </div>
            </div>
          </div>
        ) : null}

        {/* View Toggle and Filters */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between mb-6 gap-4 relative z-10">
          {/* View Toggle */}
          <div className="flex items-center space-x-2 rtl:space-x-reverse bg-gray-100 rounded-lg p-1">
            <Button
              variant={viewMode === 'list' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => handleViewModeChange('list')}
              className={viewMode === 'list' ? 'brand-gradient' : ''}
            >
              <List className="w-4 h-4 me-2" />
              {t('customers.list')}
            </Button>
            <Button
              variant={viewMode === 'map' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => handleViewModeChange('map')}
              className={viewMode === 'map' ? 'brand-gradient' : ''}
            >
              <Map className="w-4 h-4 me-2" />
              {t('customers.map')}
            </Button>
            <Button
              variant={viewMode === 'analytics' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => handleViewModeChange('analytics')}
              className={viewMode === 'analytics' ? 'brand-gradient' : ''}
              data-testid="customers-analytics-tab"
            >
              <BarChart3 className="w-4 h-4 me-2" />
              {t('customers.analytics')}
            </Button>
          </div>

          {/* Filters (list/map views only) */}
          {viewMode !== 'analytics' && (
            <div className="relative z-10">
              <CustomerFiltersComponent
                filters={filters}
                categories={categories || []}
                onFiltersChange={handleFiltersChange}
                onClearFilters={handleClearFilters}
              />
            </div>
          )}
        </div>

        {/* Content Area */}
        {viewMode === 'analytics' ? (
          <CustomersAnalytics />
        ) : viewMode === 'list' ? (
          /* Customer List View */
          <div>
            <CustomerQueryToolbar
              categories={categories || []}
              active={!!customerQuery}
              matchCount={customerQuery ? displayCount : null}
              loading={isQueryLoading}
              root={queryRoot}
              onRootChange={setQueryRoot}
              onApply={(expression) => setCustomerQuery(expression)}
              onClear={() => setCustomerQuery(null)}
            />
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {displayCustomers.map((customer: Customer) => (
              <Card 
                key={customer.uuid} 
                className="hover:shadow-md transition-shadow cursor-pointer"
                onClick={() => setLocation(`/customers/${customer.uuid}`)}
              >
                <CardHeader className="pb-4">
                  <div className="flex items-start justify-between">
                    <div>
                      <h3 className="text-lg font-semibold text-gray-900 truncate">
                        {customer.company_name}
                      </h3>
                      <p className="text-sm text-gray-600">{customer.full_name}</p>
                    </div>
                    <Badge variant="secondary" className="ms-2 capitalize">
                      {te(customer.category)}
                    </Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div>
                    <p className="text-xs text-gray-500">{t('customers.contact')}</p>
                    <p className="text-sm text-gray-900">{customer.phone_number}</p>
                    {customer.email_address && (
                      <p className="text-sm text-gray-600">{customer.email_address}</p>
                    )}
                  </div>
                  
                  <div>
                    <p className="text-xs text-gray-500">{t('common.address')}</p>
                    <p className="text-sm text-gray-900 line-clamp-2">{customer.full_address}</p>
                  </div>

                  {customer.notes && (
                    <div>
                      <p className="text-xs text-gray-500">{t('common.notes')}</p>
                      <p className="text-sm text-gray-700 line-clamp-2">{customer.notes}</p>
                    </div>
                  )}

                  {customer.tags && customer.tags.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {customer.tags.map((tag) => (
                        <Badge key={tag} variant="outline" className="text-xs font-normal">
                          {/* predefined tags translate via the catalog; custom stay raw
                              (labelFor renders directly — no te, it can mangle custom tags) */}
                          {labelFor(tag)}
                        </Badge>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
          </div>
        ) : (
          /* Customer Map View */
          <div>
            <CustomerQueryToolbar
              categories={categories || []}
              active={!!customerQuery}
              matchCount={customerQuery ? displayCount : null}
              loading={isQueryLoading}
              root={queryRoot}
              onRootChange={setQueryRoot}
              onApply={(expression) => setCustomerQuery(expression)}
              onClear={() => setCustomerQuery(null)}
            />
          <div className="h-[600px] rounded-lg overflow-hidden border relative z-0" dir="ltr">
            {isMapLoading && (
              <div className="absolute inset-0 bg-white bg-opacity-75 flex items-center justify-center z-20">
                <div className="text-center">
                  <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-indigo-500 mx-auto mb-2"></div>
                  <p className="text-sm text-gray-600">{t('customers.loadingCustomers')}</p>
                </div>
              </div>
            )}
            <CustomerMap
              key={`map-${mapKey}`} // Force remount when switching to map view
              customers={displayCustomers}
              onBoundsChange={handleMapBoundsChange}
              center={[33.5138, 36.2765]}
              zoom={10}
              fitToCustomers={!!customerQuery}
              customerQuery={customerQuery}
            />
          </div>
          </div>
        )}

        {viewMode === 'list' && displayCount === 0 && !isLoading && !isQueryLoading && (
          <div className="text-center py-12">
            {customerQuery ? (
              <>
                <h3 className="text-lg font-semibold text-gray-900 mb-2">{t('customers.queryNoMatches')}</h3>
                <p className="text-gray-600 mb-4">{t('customers.queryNoMatchesHint')}</p>
              </>
            ) : (
              <>
                <h3 className="text-lg font-semibold text-gray-900 mb-2">{t('customers.noCustomersFound')}</h3>
                <p className="text-gray-600 mb-4">
                  {Object.keys(filters).some(key => key !== 'page' && key !== 'per_page' && filters[key as keyof CustomerFilters])
                    ? t('customers.tryAdjustingFilters')
                    : t('customers.getStartedFirst')}
                </p>
                <AddCustomerDialog categories={categories || []} />
              </>
            )}
          </div>
        )}
        
        {viewMode === 'map' && displayCount === 0 && !isMapLoading && !isQueryLoading && (
          <div className="text-center py-12">
            {/* while a query owns the map, "pan and zoom" is dead advice —
                the bounds fetch is off; the fix is editing or clearing the query */}
            {customerQuery ? (
              <>
                <h3 className="text-lg font-semibold text-gray-900 mb-2">{t('customers.queryNoMatches')}</h3>
                <p className="text-gray-600 mb-4">{t('customers.queryNoMatchesHint')}</p>
              </>
            ) : (
              <>
                <h3 className="text-lg font-semibold text-gray-900 mb-2">{t('customers.noCustomersFoundInArea')}</h3>
                <p className="text-gray-600 mb-4">
                  {t('customers.panZoomHint')}
                </p>
                <AddCustomerDialog categories={categories || []} />
              </>
            )}
          </div>
        )}

        {/* Pagination - list view, viewport (non-query) mode only: a query
            returns its whole matching set at once, so there are no pages */}
        {viewMode === 'list' && !customerQuery && customersData && customersData.pages > 1 && (
          <div className="flex justify-center items-center space-x-4 rtl:space-x-reverse mt-8">
            <Button
              variant="outline"
              disabled={filters.page === 1}
              onClick={() => setFilters(prev => ({ ...prev, page: (prev.page || 1) - 1 }))}
            >
              {t('common.previous')}
            </Button>
            <span className="text-sm text-gray-600">
              {t('customers.pageOf', { page: filters.page || 1, total: customersData.pages })}
            </span>
            <Button
              variant="outline"
              disabled={filters.page === customersData.pages}
              onClick={() => setFilters(prev => ({ ...prev, page: (prev.page || 1) + 1 }))}
            >
              {t('common.next')}
            </Button>
          </div>
        )}
      </div>
    </AppLayout>
  );
}
