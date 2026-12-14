'use client';

import React, { useState, useEffect, useRef } from 'react';
import { useSearchParams } from 'next/navigation';
import { ProductCard } from '@/components/ProductCard';
import type { Product } from '@/types/workbench.types';
import { useCart } from '@/context/CartContext';
import { useConfig } from '@/context/ConfigContext';
import { createDirectOrderPayload, type OrderDetails } from '@/components/OfficialCheckout';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';
import { LoadingState } from '@/components/states/LoadingState';
import { CatalogPageSkeleton } from '@/components/states/CatalogPageSkeleton';
import { ErrorState } from '@/components/states/ErrorState';
import { ShoppingBag, RefreshCw, Search, X, Check, ArrowDownUp, CheckCircle2, LayoutGrid } from 'lucide-react';
import { PageBanner } from '@/components/PageBanner';
import { useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { getApiEndpoint } from '@/utils/apiConfig';
import { trackEvent } from '@/utils/analytics';
import { useDelayedLoading } from '@/hooks/useDelayedLoading';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { DarkSelect } from '@/components/primitives/DarkSelect';

interface CatalogResponse {
  items: Product[];
  total?: number;
  count?: number;
  in_stock_sku_count?: number;
}

const fetchCatalogData = async (
  category: string,
  query: string = '',
  sortBy: string = 'relevance',
  inStockOnly: boolean = false,
  signal?: AbortSignal
): Promise<CatalogResponse> => {
  const catParam = category === 'ALL' ? 'all' : category;
  const queryParam = query ? `&query=${encodeURIComponent(query)}` : '';
  const sortParam = `&sort_by=${encodeURIComponent(sortBy)}`;
  const stockParam = inStockOnly ? '&in_stock_only=true' : '';
  const endpoint = getApiEndpoint(
    `/commerce/catalog?category=${catParam}&limit=12&offset=0${queryParam}${sortParam}${stockParam}`
  );

  const res = await fetch(endpoint, {
    signal,
    headers: {
      'x-api-key': process.env.NEXT_PUBLIC_API_KEY || '',
    },
  });
  if (!res.ok) {
    throw new Error(`Catalog query failed with status: ${res.status}`);
  }
  return res.json();
};

function CatalogGridSkeleton() {
  return <CatalogPageSkeleton count={12} />;
}

function ErrorBoundaryView({
  error,
  onRetry,
}: {
  error: { message: string; code: string; details?: string };
  onRetry: () => void;
}) {
  return (
    <ErrorState
      title="FastAPI Inventory Alert"
      message={error.message}
      code={error.code}
      details={error.details}
      onRetry={onRetry}
    />
  );
}

export default function ProductsClient() {
  const { catalogTotalCount } = useConfig();
  const { addToCart } = useCart();
  const searchParams = useSearchParams();
  const [selectedCategory, setSelectedCategory] = useState('ALL');
  const [searchFilter, setSearchFilter] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortBy, setSortBy] = useState<'relevance' | 'price_asc' | 'price_desc'>('relevance');
  const [inStockOnly, setInStockOnly] = useState(false);

  // Sync category with URL search param e.g. /products?category=Wearables
  useEffect(() => {
    const cat = searchParams.get('category');
    if (cat) {
      const validCategories = ['Electronics', 'Wearables', 'Power', 'Apparel', 'Dairy', 'Bakery'];
      const matched = validCategories.find((c) => c.toLowerCase() === cat.toLowerCase());
      if (matched && matched !== selectedCategory) {
        setSelectedCategory(matched);
      }
    }
  }, [searchParams, selectedCategory]);

  // Restore search, sort and stock filter from a shared link, once.
  const restoredFromUrl = useRef(false);
  useEffect(() => {
    if (restoredFromUrl.current) return;
    restoredFromUrl.current = true;
    const q = searchParams.get('q');
    const sort = searchParams.get('sort');
    if (q) {
      setSearchFilter(q);
      setDebouncedSearch(q);
    }
    if (sort === 'price_asc' || sort === 'price_desc') setSortBy(sort);
    if (searchParams.get('stock') === '1') setInStockOnly(true);
  }, [searchParams]);

  // Keep the address bar in step with the filters so a view can be shared and survives reload and Back.
  useEffect(() => {
    if (!restoredFromUrl.current || typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    const set = (key: string, value: string | null) => (value ? params.set(key, value) : params.delete(key));
    set('q', debouncedSearch.trim() || null);
    set('category', selectedCategory !== 'ALL' ? selectedCategory : null);
    set('sort', sortBy !== 'relevance' ? sortBy : null);
    set('stock', inStockOnly ? '1' : null);
    const next = `${window.location.pathname}${params.toString() ? `?${params}` : ''}`;
    if (next !== `${window.location.pathname}${window.location.search}`) window.history.replaceState(null, '', next);
  }, [debouncedSearch, selectedCategory, sortBy, inStockOnly]);

  // 4G-optimized 300ms debounce
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedSearch(searchFilter);
    }, 300);
    return () => clearTimeout(handler);
  }, [searchFilter]);

  const [paginatedProducts, setPaginatedProducts] = useState<Product[]>([]);
  const [isPaginating, setIsPaginating] = useState(false);
  const [hasMoreCatalog, setHasMoreCatalog] = useState(true);
  const [settlementOrder, setSettlementOrder] = useState<OrderDetails | null>(null);

  // Track catalog filtering analytics beacon
  useEffect(() => {
    trackEvent('catalog_filter', {
      category: selectedCategory,
      search: debouncedSearch,
      in_stock_only: inStockOnly,
      sort_by: sortBy,
    });
  }, [selectedCategory, debouncedSearch, inStockOnly, sortBy]);

  const {
    data: catalogData,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<CatalogResponse>({
    queryKey: ['catalog', selectedCategory, debouncedSearch, sortBy, inStockOnly],
    queryFn: ({ signal }) =>
      fetchCatalogData(selectedCategory, debouncedSearch, sortBy, inStockOnly, signal),
  });

  useEffect(() => {
    setPaginatedProducts([]);
    setHasMoreCatalog(true);
  }, [selectedCategory, debouncedSearch, sortBy, inStockOnly]);

  const products: Product[] = [
    ...(catalogData?.items || []),
    ...paginatedProducts,
  ];

  const isInitialLoad = isLoading && products.length === 0;
  const delayedLoading = useDelayedLoading(isLoading, 180, isInitialLoad);
  const showLoading = isInitialLoad || (delayedLoading && products.length > 0);

  const apiError = isError
    ? {
      message: (error as Error)?.message || 'Could not connect to FastAPI inventory service.',
      code: 'CATALOG_FETCH_ERR',
      details: 'Ensure backend server is running on port 8000.',
    }
    : null;

  const loadMoreCatalog = async () => {
    setIsPaginating(true);
    try {
      const catParam = selectedCategory === 'ALL' ? 'all' : selectedCategory;
      const queryParam = debouncedSearch ? `&query=${encodeURIComponent(debouncedSearch)}` : '';
      const sortParam = `&sort_by=${encodeURIComponent(sortBy)}`;
      const stockParam = inStockOnly ? '&in_stock_only=true' : '';
      const currentFilteredCount = products.length;
      const endpoint = getApiEndpoint(
        `/commerce/catalog?category=${catParam}&limit=12&offset=${currentFilteredCount}${queryParam}${sortParam}${stockParam}`
      );

      const res = await fetch(endpoint, {
        headers: {
          'x-api-key': process.env.NEXT_PUBLIC_API_KEY || '',
        },
      });
      if (res.ok) {
        const data = await res.json();
        if (data.items && data.items.length > 0) {
          setPaginatedProducts((prev) => {
            const existingIds = new Set([
              ...(catalogData?.items || []).map((p) => p.id),
              ...prev.map((p) => p.id),
            ]);
            const newItems = data.items.filter((item: Product) => !existingIds.has(item.id));
            return [...prev, ...newItems];
          });
          if (data.items.length < 12) setHasMoreCatalog(false);
        } else {
          setHasMoreCatalog(false);
        }
      }
    } catch (err) {
      console.error('Failed to load more catalog items:', err);
      toast.error('Failed to load additional products.');
    } finally {
      setIsPaginating(false);
    }
  };

  const handleAddToCart = (product: Product) => {
    addToCart(product);
    toast.success(`Added ${product.title} to cart`);
  };

  const handleInitiateProductCheckout = (product: Product) => {
    const orderDetails = createDirectOrderPayload(product);
    setSettlementOrder(orderDetails);
  };

  const categories = ['ALL', 'Apparel', 'Dairy', 'Bakery', 'Wearables', 'Power', 'Electronics'];

  const totalDisplayCount: number | null = catalogData?.in_stock_sku_count ?? catalogData?.total ?? (catalogTotalCount || null);

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-[#FAFAFA] flex flex-col font-sans selection:bg-[#0052FF] selection:text-[#0052FF]">
      <div className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <main className="flex-1 flex flex-col gap-6 w-full max-w-full overflow-hidden transition-all duration-300">
          <BreadcrumbNav items={[{ label: 'Products' }]} />

          {/* Catalog Header Banner */}
          <PageBanner
            title="Merchant Inventory & Product Explorer"
            description="Search the catalog in plain language, see live stock, and negotiate the price."
            badgeText="VERIFIED MERCHANT CATALOG"
            BadgeIcon={LayoutGrid}
            statsLabel="Active SKUs:"
            statsValue={`${totalDisplayCount === null ? '…' : totalDisplayCount.toLocaleString('en-IN')} Products`}
          />

          {/* Sticky 4G-Optimized Hybrid Search & Filter Toolbar */}
          <div className="sticky top-2 z-20 bg-[#141414] border border-[#27272A] rounded-[8px] p-3 sm:p-4 space-y-3">
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
              {/* Search Bar with 300ms Debounce */}
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-[#71717A] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  aria-label="Search catalog products"
                  placeholder="Search products by name, SKU, spec, or category..."
                  value={searchFilter}
                  onChange={(e) => setSearchFilter(e.target.value)}
                  className="w-full pl-9 pr-8 py-2 rounded-[6px] bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA] placeholder:text-[#71717A] text-xs font-mono focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] transition-all"
                />
                {searchFilter && (
                  <button
                    onClick={() => setSearchFilter('')}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 p-2 min-w-8 min-h-8 inline-flex items-center justify-center text-[#71717A] hover:text-[#FAFAFA] rounded cursor-pointer"
                    aria-label="Clear search"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {/* Controls: Sort Dropdown, In-Stock Toggle, and Refresh */}
              <div className="flex items-center gap-2 shrink-0">
                <DarkSelect
                  ariaLabel="Sort products"
                  value={sortBy}
                  onChange={(val) => setSortBy(val as any)}
                  className="w-48"
                  size="md"
                  icon={<ArrowDownUp className="w-3.5 h-3.5" />}
                  options={[
                    { value: 'relevance', label: 'Relevance / Hybrid' },
                    { value: 'price_asc', label: 'Price: Low to High' },
                    { value: 'price_desc', label: 'Price: High to Low' },
                  ]}
                />

                <button
                  onClick={() => setInStockOnly(!inStockOnly)}
                  className={`h-9 px-3.5 rounded-md text-xs font-mono font-medium border transition-colors flex items-center gap-1.5 whitespace-nowrap shrink-0 cursor-pointer ${inStockOnly
                    ? 'bg-[#059669] text-white font-bold border-transparent'
                    : 'bg-[#1E1E1E] hover:bg-[#262626] text-[#FAFAFA] border border-[#27272A]'
                    }`}
                  aria-pressed={inStockOnly}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${inStockOnly ? 'bg-[#FAFAFA]' : 'bg-[#71717A]'}`} />
                  In Stock
                </button>

                <button
                  aria-label="Refresh product catalog"
                  onClick={() => {
                    setPaginatedProducts([]);
                    refetch();
                  }}
                  className="h-9 w-9 shrink-0 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] flex items-center justify-center text-[#FAFAFA] transition-colors cursor-pointer"
                  title="Refresh Catalog"
                >
                  <RefreshCw className={`w-4 h-4 ${isLoading ? 'animate-spin' : ''}`} />
                </button>
              </div>
            </div>

            {/* Category Filter Pills */}
            <div className="flex items-center gap-2 overflow-x-auto p-0.5 pb-1 scrollbar-none">
              {categories.map((c) => (
                <button
                  key={c}
                  onClick={() => setSelectedCategory(c)}
                  className={`px-3 py-2 min-h-9 rounded-[5px] text-xs font-semibold whitespace-nowrap transition-all cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0052FF] ${selectedCategory === c
                    ? 'bg-[#0052FF] text-white font-bold'
                    : 'bg-[#1E1E1E] text-[#71717A] hover:text-[#FAFAFA] border border-[#27272A] hover:bg-[#262626]'
                    }`}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {apiError && (
            <ErrorBoundaryView
              error={apiError}
              onRetry={() => {
                setPaginatedProducts([]);
                refetch();
              }}
            />
          )}

          {showLoading ? (
            <CatalogGridSkeleton />
          ) : (
            <div className="flex flex-col gap-5">
              {!isLoading && products.length === 0 ? (
                <div className="p-8 text-center text-[#71717A] bg-[#141414] border border-[#27272A] rounded-[8px]">
                  <p className="text-sm font-medium text-[#FAFAFA]">No products found for "{searchFilter || selectedCategory}".</p>
                  <p className="text-xs text-[#71717A] mt-1">
                    {/(?:under|below|less than|within|upto|up to)\s*₹?\s*[\d,]+/i.test(searchFilter)
                      ? 'The price limit in your search is applied as a filter. Try a higher limit or a broader term.'
                      : 'Try broadening your search term or selecting another category.'}
                  </p>
                  <button
                    onClick={() => {
                      setSelectedCategory('ALL');
                      setSearchFilter('');
                      setInStockOnly(false);
                      setSortBy('relevance');
                    }}
                    className="mt-3 px-4 py-1.5 bg-[#0052FF] hover:bg-[#0043D1] text-white rounded text-xs font-semibold cursor-pointer transition-colors"
                  >
                    Reset Filters
                  </button>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
                  {products.map((p) => (
                    <ProductCard
                      key={p.id}
                      product={p}
                      onCheckout={handleInitiateProductCheckout}
                      onAddToCart={handleAddToCart}
                      isLoading={isLoading}
                      hasActiveSearchQuery={Boolean(debouncedSearch.trim())}
                    />
                  ))}
                </div>
              )}

              {isPaginating && (
                <div className="mt-5">
                  <CatalogPageSkeleton count={3} />
                </div>
              )}

              {hasMoreCatalog && products.length > 0 && (
                <button
                  aria-label="Load more catalog products"
                  onClick={loadMoreCatalog}
                  disabled={isPaginating}
                  className="w-full py-3 bg-[#1E1E1E] border border-[#27272A] hover:bg-[#262626] hover:border-[#0052FF] text-xs font-semibold text-[#FAFAFA] rounded-[6px] transition-colors flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
                >
                  {isPaginating ? (
                    <>
                      <RefreshCw className="w-3.5 h-3.5 animate-spin" /> Loading More Products...
                    </>
                  ) : (
                    'Load More Products'
                  )}
                </button>
              )}
            </div>
          )}
        </main>
      </div>

      {settlementOrder && (
        <AutonomousSettlementModal
          isOpen={Boolean(settlementOrder)}
          onClose={() => setSettlementOrder(null)}
          order={settlementOrder}
          onSuccess={async (paymentId, orderId) => {
            toast.success(`Settlement verified and persisted! Order ID: ${orderId}`);
          }}
          onFailure={(err) => {
            toast.error(err || 'Settlement failed.');
          }}
        />
      )}
    </div>
  );
}
