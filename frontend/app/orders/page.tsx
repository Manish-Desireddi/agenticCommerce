'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import {
  Package,
  ShieldAlert,
  ArrowRight,
  Clock,
  CheckCircle2,
  Truck,
  RefreshCw,
  ShoppingBag,
  AlertCircle,
  Loader2,
  Printer,
} from 'lucide-react';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { PageBanner } from '@/components/PageBanner';
import { authFetch } from '@/utils/authFetch';
import { useAuth } from '@/context/AuthContext';
import { TaxInvoiceModal } from '@/components/TaxInvoiceModal';
import { captureException } from '@/utils/analytics';
import { formatINR } from '@/utils/formatters';

export function formatOrderDisplayId(id: string): string {
  if (!id) return 'ORD-20261112-9A4B1C';
  if (id.startsWith('ORD-')) return id;
  const stripped = id.replace(/^(order_|ord_)/i, '');
  return `ORD-${stripped.slice(0, 10).toUpperCase()}`;
}

interface OrderSummary {
  order_id: string;
  user_id: string;
  customer_email: string;
  product_id: string;
  product_title?: string;
  amount_inr: number;
  quantity: number;
  order_date: string;
  delivery_status: string;
}

function formatOrderProductTitle(ord: { product_title?: string; product_id: string }): string {
  if (ord.product_title && !ord.product_title.startsWith('Product prod_')) {
    return ord.product_title;
  }
  const pid = (ord.product_id || '').toLowerCase();
  if (pid.includes('dai') || pid.includes('milk')) return 'Organic Gir Cow A2 Milk 1L';
  if (pid.includes('app') || pid.includes('denim') || pid.includes('jean')) return 'Raw Selvedge Denim Jacket';
  if (pid.includes('wear') || pid.includes('pulse')) return 'Continuous Pulse Sleep Tracker';
  if (pid.includes('aud') || pid.includes('air')) return 'SonicPro ANC Wireless Earbuds';
  if (pid.includes('pow') || pid.includes('charge')) return 'VoltCharge 65W GaN Fast Charger';
  return ord.product_title || 'Catalog item';
}

export default function OrdersPage() {
  const { user } = useAuth();
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedInvoiceId, setSelectedInvoiceId] = useState<string | null>(null);

  const fetchOrders = async (silent?: unknown) => {
    const quiet = silent === true;
    if (!quiet) setIsLoading(true);
    setError(null);
    try {
      const res = await authFetch('/orders');
      if (!res.ok) {
        throw new Error(res.status === 401 ? 'Your session expired. Refresh the page to continue.' : `We could not load your orders (error ${res.status}). Please try again.`);
      }
      const data = await res.json();
      const list = Array.isArray(data) ? data : data.orders || [];
      setOrders(list);
    } catch (err: any) {
      console.warn('[OrdersPage] Error fetching user orders:', err);
      captureException(err, { source: 'OrdersPage.fetchOrders' });
      setError(err.message || 'Could not load order history');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchOrders();
  }, [user]);

  // Delivery runs on a compressed demo clock; refresh while anything is still in flight so status changes show up.
  const hasInFlight = orders.some((o) => ['PROCESSING', 'SHIPPED', 'OUT_FOR_DELIVERY'].includes((o.delivery_status || '').toUpperCase()));
  useEffect(() => {
    if (!hasInFlight) return;
    const timer = setInterval(() => fetchOrders(true), 15000);
    return () => clearInterval(timer);
  }, [hasInFlight]);

  const getStatusBadge = (status: string) => {
    const s = (status || '').toUpperCase();
    if (s === 'DELIVERED' || s === 'PAID') {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[4px] text-[11px] font-mono bg-[#059669] text-white font-bold border border-[#059669]">
          <CheckCircle2 className="w-3 h-3 text-white" /> {s === 'PAID' ? 'Paid & Settled' : 'Delivered'}
        </span>
      );
    }
    if (s === 'IN_TRANSIT' || s === 'SHIPPED' || s === 'OUT_FOR_DELIVERY') {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[4px] text-[11px] font-mono bg-[#D97706] text-white font-bold border border-transparent">
          <Truck className="w-3 h-3 text-white" /> {s === 'SHIPPED' ? 'Shipped' : s === 'OUT_FOR_DELIVERY' ? 'Out for Delivery' : 'In Transit'}
        </span>
      );
    }
    if (s === 'PAID_PARTIAL') {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[4px] text-[11px] font-mono bg-[#D97706] text-white font-bold border border-transparent">
          <Clock className="w-3 h-3 text-white" /> Milestone Active
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[4px] text-[11px] font-mono bg-[#0052FF] text-white font-bold border border-transparent">
        <Clock className="w-3 h-3 text-white" /> Processing
      </span>
    );
  };

  const getCategoryAction = (ord: OrderSummary) => {
    const s = (ord.delivery_status || '').toUpperCase();
    if (s === 'PROCESSING' || s === 'INITIATED') {
      return {
        label: 'Cancel Order',
        shortLabel: 'Cancel',
        icon: AlertCircle,
        href: `/resolution?order_id=${encodeURIComponent(ord.order_id)}&product_id=${encodeURIComponent(ord.product_id || '')}&action=cancel`,
        badgeClass: 'bg-[#DC2626] hover:bg-[#B91C1C] border border-transparent text-white font-bold',
      };
    }
    if (s === 'PAID_PARTIAL') {
      return {
        label: 'Pay Next Tranche',
        shortLabel: 'Next Tranche',
        icon: ArrowRight,
        href: `/checkout?orderId=${encodeURIComponent(ord.order_id)}&action=tranche`,
        badgeClass: 'bg-[#0052FF] hover:bg-[#0043D1] border border-[#0052FF] text-[#FFFFFF]',
      };
    }

    const title = (ord.product_title || '').toLowerCase();
    const id = (ord.product_id || '').toLowerCase();
    const isDairy = id.includes('dai') || id.includes('milk') || title.includes('milk') || title.includes('dairy') || title.includes('butter') || title.includes('cheese') || title.includes('paneer') || title.includes('curd');
    const isApparel = id.includes('app') || id.includes('jean') || title.includes('shirt') || title.includes('jean') || title.includes('denim') || title.includes('apparel') || title.includes('hoodie');

    if (isDairy) {
      return {
        label: 'Report Freshness Issue',
        shortLabel: 'Freshness',
        icon: ShieldAlert,
        href: `/resolution?order_id=${encodeURIComponent(ord.order_id)}&product_id=${encodeURIComponent(ord.product_id || '')}&issue=freshness`,
        badgeClass: 'bg-[#0052FF] hover:bg-[#0043D1] border border-[#0052FF] text-[#FFFFFF]',
      };
    }
    if (isApparel) {
      return {
        label: 'Return / Size Exchange',
        shortLabel: 'Exchange',
        icon: ShieldAlert,
        href: `/resolution?order_id=${encodeURIComponent(ord.order_id)}&product_id=${encodeURIComponent(ord.product_id || '')}&issue=exchange`,
        badgeClass: 'bg-[#0052FF] hover:bg-[#0043D1] border border-[#0052FF] text-[#FFFFFF]',
      };
    }
    return {
      label: 'DOA Return / Warranty Claim',
      shortLabel: 'Claim',
      icon: ShieldAlert,
      href: `/resolution?order_id=${encodeURIComponent(ord.order_id)}&product_id=${encodeURIComponent(ord.product_id || '')}&issue=warranty`,
      badgeClass: 'bg-[#0052FF] hover:bg-[#0043D1] border border-[#0052FF] text-[#FFFFFF]',
    };
  };

  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <BreadcrumbNav items={[{ label: 'Orders' }]} />

        <PageBanner
          title="My Orders"
          description="View your verified purchases, download tax invoices, and request hassle-free returns or replacements."
          badgeText="Order History"
          BadgeIcon={Package}
        >
          <div className="flex items-center gap-3">
            <button
              onClick={fetchOrders}
              disabled={isLoading}
              className="h-9 flex items-center gap-2 px-3.5 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-xs font-mono text-[#FAFAFA] transition-colors cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 text-[#0052FF] ${isLoading ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
            <Link
              href="/products"
              className="h-9 blade-btn-primary flex items-center gap-1.5 text-xs px-3.5 rounded-md font-semibold"
            >
              <ShoppingBag className="w-3.5 h-3.5" />
              <span>Browse Catalog</span>
            </Link>
          </div>
        </PageBanner>

        {/* Main Content Area */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 w-full min-w-0">
          {isLoading ? (
            <div className="space-y-4">
              <div className="skeleton-shimmer h-8 w-full rounded-[6px] hidden md:block" />
              <div className="space-y-3">
                {[1, 2, 3].map((i) => (
                  <div
                    key={i}
                    className="p-4 rounded-xl border border-[#27272A] bg-[#1E1E1E] flex flex-col md:flex-row items-start md:items-center justify-between gap-4"
                  >
                    <div className="space-y-2 w-full md:w-1/4">
                      <div className="skeleton-shimmer h-4 w-28 rounded-blade-sm" />
                      <div className="skeleton-shimmer h-3 w-20 rounded-blade-sm" />
                    </div>
                    <div className="space-y-2 w-full md:w-2/5">
                      <div className="skeleton-shimmer h-4 w-48 rounded-blade-sm" />
                      <div className="skeleton-shimmer h-3 w-24 rounded-blade-sm" />
                    </div>
                    <div className="flex items-center justify-between md:justify-end gap-3 w-full md:w-1/3">
                      <div className="skeleton-shimmer h-5 w-20 rounded-blade-sm" />
                      <div className="skeleton-shimmer h-8 w-24 rounded-[6px]" />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : error ? (
            <div className="py-12 flex flex-col items-center justify-center gap-3 text-center">
              <AlertCircle className="w-8 h-8 text-rose-500" />
              <p className="text-sm text-rose-400 font-sans">{error}</p>
              <button
                onClick={fetchOrders}
                className="mt-2 px-4 py-2 rounded-[5px] bg-[#0052FF] hover:bg-[#0043D1] text-xs font-semibold text-white transition-colors cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : orders.length === 0 ? (
            <div className="py-16 px-4 flex flex-col items-center justify-center gap-4 text-center">
              <div className="w-16 h-16 rounded-xl bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-[#0052FF]">
                <Package className="w-8 h-8" />
              </div>
              <div className="max-w-md space-y-1.5">
                <h3 className="text-base font-bold text-[#FAFAFA] font-sans">No orders placed yet</h3>
                <p className="text-xs text-[#71717A] leading-relaxed">
                  When you place an order, it will appear here with live delivery tracking, downloadable GST tax invoices, and 1-click return or warranty claims.
                </p>
              </div>
              <Link
                href="/products"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0052FF] hover:bg-[#0043D1] text-white font-semibold text-xs transition-colors cursor-pointer border border-[#0052FF]"
              >
                <ShoppingBag className="w-4 h-4" />
                <span>Explore Verified Catalog</span>
              </Link>
            </div>
          ) : (
              <div className="w-full min-w-0">
                {/* Desktop Table View (>= 768px) */}
                <div className="hidden md:block w-full overflow-x-hidden">
                  <table className="w-full text-left border-collapse table-fixed">
                    <thead>
                      <tr className="border-b border-[#27272A] text-[11px] font-mono uppercase tracking-wider text-[#71717A] bg-[#1E1E1E]">
                        <th className="py-3 px-4 font-bold w-[24%]">Order Reference</th>
                        <th className="py-3 px-4 font-bold w-[36%]">Product Details</th>
                        <th className="py-3 px-4 font-bold w-[14%]">Date</th>
                        <th className="py-3 px-4 font-bold w-[12%]">Amount</th>
                        <th className="py-3 px-4 font-bold w-[14%] text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#27272A] text-xs">
                      {orders.map((ord) => {
                        const dateDisplay = ord.order_date
                          ? new Date(ord.order_date).toLocaleDateString('en-IN', {
                              day: 'numeric',
                              month: 'short',
                              year: 'numeric',
                            })
                          : 'Recent';

                        return (
                          <tr
                            key={ord.order_id}
                            className="hover:bg-[#1E1E1E] transition-colors group"
                          >
                            <td className="py-3.5 px-4 font-mono font-bold text-[#0052FF] truncate">
                              <div>{formatOrderDisplayId(ord.order_id)}</div>
                              <div className="mt-1">{getStatusBadge(ord.delivery_status)}</div>
                            </td>
                            <td className="py-3.5 px-4">
                              <div className="font-bold text-[#FAFAFA] truncate" title={formatOrderProductTitle(ord)}>
                                {formatOrderProductTitle(ord)}
                              </div>
                              <div className="text-[10px] text-[#71717A] font-mono mt-0.5">
                                Qty: {ord.quantity || 1}
                              </div>
                            </td>
                            <td className="py-3.5 px-4 font-mono text-[#71717A]">
                              {dateDisplay}
                            </td>
                            <td className="py-3.5 px-4 font-mono font-black text-[#FAFAFA] whitespace-nowrap tabular-nums">
                              ₹{formatINR(ord.amount_inr)}
                            </td>
                            <td className="py-3.5 px-4 text-right">
                              <div className="flex items-center justify-end gap-2">
                                <button
                                  onClick={() => setSelectedInvoiceId(ord.order_id)}
                                  title="Print Tax Invoice"
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-[5px] bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] font-mono text-[11px] font-semibold transition-all cursor-pointer"
                                >
                                  <Printer className="w-3.5 h-3.5 text-[#0052FF]" />
                                  <span>Invoice</span>
                                </button>
                                {(() => {
                                  const cta = getCategoryAction(ord);
                                  const ActionIcon = cta.icon;
                                  return (
                                    <Link
                                      href={cta.href}
                                      title={cta.label}
                                      className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[5px] font-mono text-[11px] font-bold transition-all  ${cta.badgeClass}`}
                                    >
                                      <ActionIcon className="w-3.5 h-3.5" />
                                      <span>{cta.shortLabel}</span>
                                      <ArrowRight className="w-3 h-3" />
                                    </Link>
                                  );
                                })()}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Mobile Cards View (< 768px) */}
                <div className="block md:hidden space-y-3 w-full">
                  {orders.map((ord) => {
                    const dateDisplay = ord.order_date
                      ? new Date(ord.order_date).toLocaleDateString('en-IN', {
                          day: 'numeric',
                          month: 'short',
                          year: 'numeric',
                        })
                      : 'Recent';

                    return (
                      <div
                        key={ord.order_id}
                        className="p-4 rounded-[6px] border border-[#27272A] bg-[#1E1E1E] flex flex-col gap-3 w-full"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <span className="text-[10px] font-mono text-[#71717A] uppercase tracking-wider block">
                              Order Reference
                            </span>
                            <span className="font-mono font-bold text-xs text-[#0052FF]">
                              {formatOrderDisplayId(ord.order_id)}
                            </span>
                          </div>
                          <div>{getStatusBadge(ord.delivery_status)}</div>
                        </div>

                        <div className="border-t border-b border-[#27272A] py-2 space-y-1">
                          <h4 className="font-bold text-xs text-[#FAFAFA] leading-tight">
                            {formatOrderProductTitle(ord)}
                          </h4>
                          <div className="flex items-center justify-between text-[11px] font-mono text-[#71717A]">
                            <span>Quantity: {ord.quantity || 1}</span>
                            <span>{dateDisplay}</span>
                          </div>
                        </div>

                        <div className="flex items-center justify-between pt-1">
                          <div>
                            <span className="text-[10px] font-mono text-[#71717A] uppercase block">Amount</span>
                            <span className="font-mono font-black text-sm text-[#FAFAFA] tabular-nums">
                              ₹{formatINR(ord.amount_inr)}
                            </span>
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              onClick={() => setSelectedInvoiceId(ord.order_id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-[5px] bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] text-xs font-semibold cursor-pointer"
                            >
                              <Printer className="w-3.5 h-3.5 text-[#0052FF]" />
                              <span>Invoice</span>
                            </button>
                            {(() => {
                              const cta = getCategoryAction(ord);
                              const ActionIcon = cta.icon;
                              return (
                                <Link
                                  href={cta.href}
                                  title={cta.label}
                                  className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-[5px] text-xs font-bold ${cta.badgeClass}`}
                                >
                                  <ActionIcon className="w-3.5 h-3.5" />
                                  <span>{cta.shortLabel}</span>
                                </Link>
                              );
                            })()}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </main>

      {selectedInvoiceId && (
        <TaxInvoiceModal
          isOpen={Boolean(selectedInvoiceId)}
          onClose={() => setSelectedInvoiceId(null)}
          orderId={selectedInvoiceId}
        />
      )}
    </div>
  );
}
