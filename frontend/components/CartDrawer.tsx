'use client';

import { splitInclusiveGst } from '@/utils/gst';
import { useDialogA11y } from '@/hooks/useDialogA11y';
import React, { useState, useEffect } from 'react';
import ReactDOM from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ShoppingBag,
  X,
  Plus,
  Minus,
  Trash2,
  ArrowRight,
  Tag,
  Loader2,
} from 'lucide-react';
import { formatINR } from '@/utils/formatters';
import { authFetch } from '@/utils/authFetch';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';

interface CartItem {
  id: string;
  title: string;
  price_inr: number;
  originalPrice?: number;
  quantity: number;
  isNegotiated?: boolean;
}

interface CartDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  items: CartItem[];
  onUpdateQuantity: (id: string, delta: number) => void;
  onRemoveItem: (id: string) => void;
  onCheckout: (applyWallet?: boolean) => void;
  isLoading?: boolean;
}

export const CartDrawer: React.FC<CartDrawerProps> = ({
  isOpen,
  onClose,
  items,
  onUpdateQuantity,
  onRemoveItem,
  onCheckout,
  isLoading = false,
}) => {
  const [mounted, setMounted] = useState(false);
  const [taxData, setTaxData] = useState<{
    gst_rate_percent: number;
    total_tax_inr: number;
    agentic_commerce_fee_inr: number;
    gross_payable_inr: number;
  } | null>(null);
  const [isTaxLoading, setIsTaxLoading] = useState(false);
  const [applyWallet, setApplyWallet] = useState(false);
  const [walletBalance, setWalletBalance] = useState<number>(0);

  useBodyScrollLock(isOpen);
  const dialogRef = useDialogA11y<HTMLDivElement>(isOpen, onClose);

  useEffect(() => {
    setMounted(true);
  }, []);

  const rawSubtotal = items.reduce((sum, item) => sum + item.price_inr * item.quantity, 0);
  const totalItemCount = items.reduce((sum, item) => sum + item.quantity, 0);
  const qualifiesForBundle = totalItemCount >= 3;
  const bundleDiscount = qualifiesForBundle ? Math.round(rawSubtotal * 0.1) : 0;
  const netSubtotal = rawSubtotal - bundleDiscount;

  useEffect(() => {
    let isMounted = true;
    const fetchBalance = async () => {
      try {
        const res = await authFetch('/auth/profile');
        if (res.ok) {
          const data = await res.json();
          if (isMounted && data && typeof data.store_credit_balance_inr === 'number') {
            setWalletBalance(data.store_credit_balance_inr);
          }
        }
      } catch {}
    };
    if (isOpen) {
      fetchBalance();
    }
    return () => {
      isMounted = false;
    };
  }, [isOpen]);

  useEffect(() => {
    let isMounted = true;
    const calculateTaxes = async () => {
      if (items.length === 0) {
        setTaxData(null);
        return;
      }
      setIsTaxLoading(true);
      try {
        const res = await authFetch('/commerce/tax/breakdown', {
          method: 'POST',
          body: JSON.stringify({
            items: items.map((i) => ({ product_id: i.id, quantity: i.quantity, price_inr: i.price_inr })),
            tax_inclusive: true,
          }),
        });
        if (res.ok) {
          const data = await res.json();
          if (isMounted) setTaxData(data);
        }
      } catch {
        // Fallback gracefully to default GST
      } finally {
        if (isMounted) setIsTaxLoading(false);
      }
    };

    if (isOpen && items.length > 0) {
      calculateTaxes();
    }
    return () => {
      isMounted = false;
    };
  }, [isOpen, items]);

  // Per-category slabs (dairy 5%, apparel 12%, electronics 18%); the bundle discount is spread pro rata.
  const gstSlabs = splitInclusiveGst(
    items.map((i) => ({
      total: rawSubtotal > 0 ? (i.price_inr * i.quantity * netSubtotal) / rawSubtotal : 0,
      category: (i as { category?: string }).category,
    }))
  );
  const estimatedGstAmount = Math.round(gstSlabs.reduce((sum, slab) => sum + slab.gst, 0));
  const estimatedGstLabel = gstSlabs.length === 1 ? `${Math.round(gstSlabs[0].rate * 100)}%` : 'mixed rates';
  const creditApplied = applyWallet ? Math.min(walletBalance, netSubtotal) : 0;
  const finalPayable = Math.max(0, netSubtotal - creditApplied);

  if (!mounted) return null;

  return ReactDOM.createPortal(
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-[200] overflow-hidden" role="dialog" aria-modal="true" aria-label="Shopping bag" ref={dialogRef}>
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="fixed inset-0 bg-black"
            onClick={onClose}
          />

          {/* Drawer Container (Desktop: Slide from Right; Mobile: Swipe-to-Dismiss Sheet) */}
          <div className="fixed inset-y-0 right-0 max-w-full flex pl-4 sm:pl-10">
            <motion.div
              initial={{ x: '100%' }}
              animate={{ x: 0 }}
              exit={{ x: '100%' }}
              transition={{ type: 'spring', stiffness: 380, damping: 32, mass: 0.8 }}
              drag="y"
              dragConstraints={{ top: 0, bottom: 0 }}
              dragElastic={{ top: 0, bottom: 0.5 }}
              onDragEnd={(_e, info) => {
                if (info.offset.y > 90 || info.velocity.y > 400) {
                  onClose();
                }
              }}
              className="w-screen max-w-md bg-[#0A0A0A] border-l border-[#27272A] flex flex-col justify-between h-full safe-pb safe-pt"
            >
              {/* Mobile Drag Indicator Handle */}
              <div className="sm:hidden w-12 h-1 bg-[#27272A] rounded-full mx-auto my-2 shrink-0 cursor-grab active:cursor-grabbing" />

              {/* Header */}
              <div className="p-4 sm:p-5 border-b border-[#27272A] flex items-center justify-between bg-[#1E1E1E] shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-lg bg-[#0A0A0A] border border-[#0052FF] flex items-center justify-center text-[#0052FF]">
                    <ShoppingBag className="w-4 h-4" />
                  </div>
                  <div>
                    <h2 className="text-sm font-bold text-[#FAFAFA] font-sans">
                      Shopping Bag
                    </h2>
                    <span className="text-[11px] font-mono text-[#71717A]">
                      {totalItemCount} {totalItemCount === 1 ? 'item' : 'items'} in session
                    </span>
                  </div>
                </div>

                <button
                  aria-label="Close Cart"
                  onClick={onClose}
                  className="tap-target-44 p-2 rounded-[5px] hover:bg-[#262626] text-[#71717A] hover:text-[#FAFAFA] transition-colors cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {/* Items List */}
              <div className="flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5 space-y-3">
                {items.length === 0 ? (
                  <div className="text-center py-16 space-y-3">
                    <div className="w-12 h-12 rounded-full bg-[#1E1E1E] text-[#71717A] flex items-center justify-center mx-auto">
                      <ShoppingBag className="w-6 h-6" />
                    </div>
                    <h4 className="text-xs font-bold text-[#FAFAFA]">Your bag is empty</h4>
                    <p className="text-[11px] text-[#71717A] max-w-[220px] mx-auto">
                      Ask the AI Copilot to find products or browse the semantic catalog.
                    </p>
                  </div>
                ) : (
                  items.map((item) => (
                    <div
                      key={item.id}
                      className="p-3.5 rounded-[6px] bg-[#141414] border border-[#27272A] flex items-center justify-between gap-3 text-xs text-[#FAFAFA]"
                    >
                      <div className="flex-1 min-w-0">
                        <h4 className="font-bold text-[#FAFAFA] truncate font-sans text-xs">
                          {item.title}
                        </h4>
                        <div className="flex items-center gap-1.5 mt-0.5">
                          <span className="text-[10px] font-mono font-bold text-[#FAFAFA] tabular-nums">
                            ₹{formatINR(item.price_inr)} each
                          </span>
                          {item.originalPrice && item.originalPrice > item.price_inr && (
                            <span className="text-[9px] font-mono text-[#71717A] line-through tabular-nums">
                              ₹{formatINR(item.originalPrice)}
                            </span>
                          )}
                          {(item.isNegotiated || (item.originalPrice && item.originalPrice > item.price_inr)) && (
                            <span className="text-[8px] font-mono font-bold px-1 py-0.2 rounded bg-[#141414] text-emerald-400 uppercase">
                              DEAL
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Quantity Stepper with 44px Hit Slop */}
                      <div className="flex items-center gap-2">
                        <div className="flex items-center rounded-[5px] bg-[#1E1E1E] border border-[#27272A] p-0.5">
                          <button
                            aria-label="Decrease quantity"
                            onClick={() => onUpdateQuantity(item.id, -1)}
                            className="tap-target-44 min-w-[36px] min-h-[36px] rounded-[4px] hover:bg-[#262626] text-[#71717A] hover:text-[#FAFAFA]"
                          >
                            <Minus className="w-3 h-3" />
                          </button>
                          <span className="w-6 text-center font-mono font-bold text-xs text-[#FAFAFA] tabular-nums">
                            {item.quantity}
                          </span>
                          <button
                            aria-label="Increase quantity"
                            onClick={() => onUpdateQuantity(item.id, 1)}
                            className="tap-target-44 min-w-[36px] min-h-[36px] rounded-[4px] hover:bg-[#262626] text-[#71717A] hover:text-[#FAFAFA]"
                          >
                            <Plus className="w-3 h-3" />
                          </button>
                        </div>

                        <button
                          aria-label="Remove Item"
                          onClick={() => onRemoveItem(item.id)}
                          className="tap-target-44 min-w-[36px] min-h-[36px] rounded-[4px] hover:bg-[#DC2626] text-[#71717A] hover:text-rose-400 transition-colors"
                          title="Remove Item"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))
                )}

                {/* Autonomous Bundle Banner */}
                {qualifiesForBundle && (
                  <div className="p-3 rounded-[6px] bg-[#1E1E1E] border border-[#0052FF] text-xs text-[#FAFAFA] flex items-center gap-2 font-mono">
                    <Tag className="w-4 h-4 text-[#0052FF] shrink-0" />
                    <div className="flex-1 text-[11px]">
                      <strong>10% Multi-Item Bundle Applied:</strong> Saved ₹{formatINR(bundleDiscount)}!
                    </div>
                  </div>
                )}
              </div>

              {/* Footer Order Summary & Checkout Action */}
              {items.length > 0 && (
                <div className="p-4 sm:p-5 border-t border-[#27272A] bg-[#1E1E1E] space-y-3 text-xs font-mono shrink-0">
                  <div className="space-y-1.5 text-[#A1A1AA]">
                    <div className="flex justify-between">
                      <span>Gross Subtotal:</span>
                      <span className="text-[#FAFAFA] font-semibold tabular-nums">
                        ₹{formatINR(rawSubtotal)}
                      </span>
                    </div>
                    {bundleDiscount > 0 && (
                      <div className="flex justify-between text-emerald-400 font-semibold">
                        <span>Bundle Discount (10%):</span>
                        <span className="tabular-nums">-₹{formatINR(bundleDiscount)}</span>
                      </div>
                    )}
                    {isTaxLoading ? (
                      <div className="flex justify-between text-[11px] text-[#71717A] animate-pulse">
                        <span>Calculating live taxes...</span>
                      </div>
                    ) : taxData ? (
                      <>
                        <div className="flex justify-between text-[11px] text-[#A1A1AA]">
                          <span>GST ({taxData.gst_rate_percent}%):</span>
                          <span className="tabular-nums">₹{formatINR(taxData.total_tax_inr)}</span>
                        </div>
                        <div className="flex justify-between text-[11px] text-[#A1A1AA]">
                          <span>Gateway MDR (2%):</span>
                          <span className="tabular-nums">₹{formatINR(taxData.agentic_commerce_fee_inr)}</span>
                        </div>
                      </>
                    ) : (
                      <div className="flex justify-between text-[11px] text-[#A1A1AA]">
                        <span>Estimated GST ({estimatedGstLabel} incl.):</span>
                        <span className="tabular-nums">₹{formatINR(estimatedGstAmount)}</span>
                      </div>
                    )}
                    {walletBalance > 0 && (
                      <div className="p-2 rounded bg-[#141414] border border-emerald-800 flex items-center justify-between text-[11px] text-emerald-300">
                        <label className="flex items-center gap-1.5 cursor-pointer font-sans font-medium">
                          <input
                            type="checkbox"
                            checked={applyWallet}
                            onChange={(e) => setApplyWallet(e.target.checked)}
                            className="rounded text-emerald-500 focus:ring-emerald-500"
                          />
                          <span>Apply Store Credit (₹{formatINR(walletBalance)})</span>
                        </label>
                        {applyWallet && (
                          <span className="font-mono font-bold text-emerald-400 tabular-nums">
                            -₹{formatINR(creditApplied)}
                          </span>
                        )}
                      </div>
                    )}
                    <div className="flex justify-between text-sm font-bold text-[#FAFAFA] pt-2 border-t border-[#27272A]">
                      <span>Total Payable:</span>
                      <span className="text-[#0052FF] font-black text-base tabular-nums">
                        ₹{formatINR(finalPayable)}
                      </span>
                    </div>
                  </div>

                  <button
                    onClick={() => onCheckout(applyWallet)}
                    disabled={isLoading}
                    className="tap-target-44 w-full blade-btn-primary flex items-center justify-center gap-2 text-xs py-3 font-mono cursor-pointer"
                  >
                    {isLoading ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin text-white" />
                        <span>Processing Gate...</span>
                      </>
                    ) : (
                      <>
                        <span>Proceed to Agentic Commerce Checkout</span>
                        <ArrowRight className="w-3.5 h-3.5" />
                      </>
                    )}
                  </button>
                </div>
              )}
            </motion.div>
          </div>
        </div>
      )}
    </AnimatePresence>,
    document.body
  );
};
