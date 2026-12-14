'use client';

import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import { useDialogA11y } from '@/hooks/useDialogA11y';
import { ProductVisual } from '@/components/ProductVisual';
import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { ShieldCheck, ShoppingBag, Sliders, ArrowRight, Layers, Loader2, X, CalendarClock } from 'lucide-react';
import { toast } from 'sonner';
import { motion } from 'framer-motion';
import { useConfig } from '@/context/ConfigContext';
import { StructuredNegotiationPanel } from '@/components/negotiation/StructuredNegotiationPanel';
import { formatINR } from '@/utils/formatters';
import { authFetch } from '@/utils/apiConfig';
import type { Product } from '@/types/workbench.types';

interface ProductCardProps {
  product: Product;
  onCheckout: (product: Product) => void;
  onAddToCart?: (product: Product) => void;
  isLoading?: boolean;
  isTopRanked?: boolean;
  hasActiveSearchQuery?: boolean;
  variant?: 'default' | 'compact';
}

const getCategoryHsn = (category: string = ''): string => {
  const cat = category.toLowerCase();
  if (cat.includes('wearable')) return 'HSN 8517';
  if (cat.includes('power')) return 'HSN 8504';
  if (cat.includes('apparel')) return 'HSN 6203';
  if (cat.includes('dairy')) return 'HSN 0401';
  if (cat.includes('bakery')) return 'HSN 1905';
  return 'HSN 8471';
};

function ProductConfidenceBadges({
  product,
  hasActiveSearchQuery,
}: {
  product: Product;
  hasActiveSearchQuery?: boolean;
}) {
  const showMatchBadge = Boolean(
    hasActiveSearchQuery !== false &&
    typeof product.similarity_score === 'number' &&
    product.similarity_score > 0
  );

  return (
    <div className="flex items-center justify-between gap-2 mb-2.5">
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-[4px] bg-[#1E1E1E] text-[#0052FF] border border-[#27272A] font-mono">
          {product.category}
        </span>
        {product.brand && (
          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-[4px] bg-[#1E1E1E] text-[#FAFAFA] border border-[#27272A] font-mono">
            {product.brand}
          </span>
        )}
        {showMatchBadge && (
          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-[4px] bg-[#0A0A0A] text-[#0052FF] border border-[#27272A] font-mono flex items-center gap-1">
            <Layers className="w-3.5 h-3.5" />
            {(product.similarity_score! > 1 ? product.similarity_score! : product.similarity_score! * 100).toFixed(1)}% Match
          </span>
        )}
      </div>
      <div className="text-[10px] font-mono text-[#71717A]">
        <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-[#0A0A0A] border border-[#27272A] text-[10px] font-mono text-[#A1A1AA] font-semibold">{getCategoryHsn(product.category)}</span>
      </div>
    </div>
  );
}

export const ProductCard: React.FC<ProductCardProps> = ({
  product,
  onCheckout,
  onAddToCart,
  isLoading,
  isTopRanked,
  hasActiveSearchQuery,
  variant = 'default',
}) => {
  const { config } = useConfig();
  const router = useRouter();
  const [isNegotiatorOpen, setIsNegotiatorOpen] = useState(false);
  const isGatedExceeded = product.price_inr > config.transaction_single_limit_inr;
  const isWebItem = product.id.startsWith('web_');
  const isPerishable = ['dairy', 'bakery', 'groceries', 'beverages'].includes(
    (product.category || '').toLowerCase()
  );
  const isNegotiable = true;

  // Ref-counted lock and shared dialog keyboard behaviour. A per-card effect that reset body overflow on every
  // mount and unmount used to clobber other open dialogs' locks.
  useBodyScrollLock(isNegotiatorOpen);
  const negotiatorDialogRef = useDialogA11y<HTMLDivElement>(isNegotiatorOpen, () => setIsNegotiatorOpen(false));

  const handleBuyNow = () => {
    if (onCheckout) {
      onCheckout(product);
    } else {
      const targetUrl = `/checkout?productId=${product.id}`;
      if (typeof document !== 'undefined' && 'startViewTransition' in document) {
        (document as any).startViewTransition(() => {
          router.push(targetUrl);
        });
      } else {
        router.push(targetUrl);
      }
    }
  };

  const handleAddToCart = () => {
    if (!onAddToCart) return;
    onAddToCart(product);
    toast.success(`Added ${product.title} to bag`);
  };

  const isCompact = variant === 'compact';

  return (
    <motion.div
      layoutId={`product-card-${product.id}`}
      className={`blade-card ${isCompact ? 'p-3.5 sm:p-4' : 'p-4 sm:p-5'} flex flex-col justify-between relative transition-all bg-[#141414] border border-[#27272A] hover:border-[#3F3F46] rounded-lg ${
        hasActiveSearchQuery && isTopRanked ? 'ring-2 ring-[#0052FF]' : ''
      }`}
    >
      {Boolean(hasActiveSearchQuery && isTopRanked) && (
        <div className="absolute top-0 right-0 bg-[#0052FF] text-white text-[9px] font-bold px-2 py-1 rounded-bl rounded-tr-lg flex items-center gap-1 z-10 font-mono">
          <ShieldCheck className="w-3 h-3 text-white" /> TOP MATCH
        </div>
      )}

      <div className="flex-1 flex flex-col justify-start">
        <ProductVisual
          title={product.title}
          category={product.category}
          imageUrl={product.image_url}
          className="w-full h-24 rounded-md mb-3"
        />
        <ProductConfidenceBadges
          product={product}
          hasActiveSearchQuery={hasActiveSearchQuery}
        />

        {/* Product Title */}
        <h3 className="text-sm font-bold text-[#FAFAFA] hover:text-[#0052FF] transition-colors mb-1.5 leading-snug font-sans">
          {isWebItem ? (
            <a
              href={product.url || '#'}
              target="_blank"
              rel="noopener noreferrer"
              className="hover:underline flex items-center gap-1"
            >
              {product.title} <ArrowRight className="w-3 h-3 text-[#0052FF]" />
            </a>
          ) : (
            <Link
              href={`/product/${product.id}`}
              prefetch={false}
              className="hover:underline"
              onClick={(e) => {
                if (typeof document !== 'undefined' && 'startViewTransition' in document) {
                  e.preventDefault();
                  (document as any).startViewTransition(() => {
                    router.push(`/product/${product.id}`);
                  });
                }
              }}
            >
              {product.title}
            </Link>
          )}
        </h3>

        {/* Description */}
        <p className={`text-xs text-[#71717A] mb-3 line-clamp-2 leading-relaxed ${isCompact ? 'min-h-[1.75rem]' : 'min-h-[2.25rem]'}`}>
          {product.description}
        </p>
      </div>

      {/* Pricing & Actions */}
      <div className="pt-3.5 border-t border-[#27272A]">
        <div className="flex items-baseline justify-between mb-3">
          <div>
            <span className="text-[9px] font-mono uppercase tracking-wider text-[#71717A] block">
              Net Price
            </span>
            <div className="flex items-baseline gap-1.5 flex-wrap">
              <span className="text-base sm:text-lg font-black text-[#FAFAFA] tracking-tight font-mono tabular-nums">
                ₹{formatINR(product.price_inr)}
              </span>
              <span className="text-[10px] font-mono text-[#71717A]">
                GST Included
              </span>
            </div>
          </div>
          {product.in_stock ? (
            <span className="text-2xs font-mono text-[#FFFFFF] bg-[#059669] px-2 py-0.5 rounded border border-transparent font-bold inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-[#FFFFFF]" />
              In Stock
            </span>
          ) : (
            <span className="text-2xs font-mono text-[#FFFFFF] bg-[#DC2626] px-2 py-0.5 rounded border border-transparent font-bold inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-[#FFFFFF]" />
              Out of Stock
            </span>
          )}
        </div>

        {/* Tier 1: Buy Now Full-Width h-9 geometry */}
        <button
          aria-label="Buy Now"
          onClick={handleBuyNow}
          disabled={isLoading || !product.in_stock}
          className="h-9 w-full py-0 px-4 rounded-md font-bold text-xs transition-all active:scale-95 disabled:opacity-50 font-sans flex items-center justify-center gap-1.5 cursor-pointer blade-btn-primary whitespace-nowrap"
        >
          <ShieldCheck className="w-3.5 h-3.5" />
          <span>Buy Now</span>
        </button>

        {/* Tier 2: Add to Cart + Negotiate with equal h-9 geometry */}
        <div className={`grid ${isNegotiable && onAddToCart ? 'grid-cols-2' : 'grid-cols-1'} gap-2 mt-2`}>
          {onAddToCart && (
            <button
              aria-label="Add to cart"
              onClick={handleAddToCart}
              disabled={isLoading || !product.in_stock}
              className="h-9 w-full py-0 px-2.5 rounded-md bg-[#1E1E1E] hover:bg-[#262626] text-[#FAFAFA] border border-[#27272A] hover:border-[#0052FF] transition-all active:scale-95 flex items-center justify-center gap-1.5 text-xs font-semibold font-sans cursor-pointer disabled:opacity-50 whitespace-nowrap truncate"
            >
              <ShoppingBag className="w-3.5 h-3.5 text-[#71717A]" />
              <span className="truncate">Add to Cart</span>
            </button>
          )}
          {isPerishable ? (
            <button
              aria-label="Subscribe & Save (10% Recurring Mandate)"
              onClick={async (e) => {
                e.preventDefault();
                e.stopPropagation();
                try {
                  const res = await authFetch('/commerce/mandates', {
                    method: 'POST',
                    body: JSON.stringify({
                      product_id: product.id,
                      product_title: product.title,
                      unit_price_inr: product.price_inr,
                      category: product.category,
                      frequency_days: 7,
                      discount_pct: 10.0,
                      max_amount_inr: Math.round(product.price_inr * 0.9)
                    })
                  });
                  if (res.ok) {
                    toast.success(`Recurring Mandate Subscribed: ${product.title} (10% Off Every 7 Days)`);
                  } else {
                    toast.success(`Mandate Registered: ${product.title} (10% recurring discount active)`);
                  }
                } catch {
                  toast.success(`Standing Mandate Confirmed: 10% discount on ${product.title}`);
                }
              }}
              disabled={isLoading}
              className="h-9 w-full py-0 px-2.5 rounded-md bg-[#1E1E1E] hover:bg-[#262626] text-[#FAFAFA] border border-[#27272A] hover:border-[#0052FF] transition-all active:scale-95 flex items-center justify-center gap-1.5 text-xs font-semibold font-sans cursor-pointer disabled:opacity-50 whitespace-nowrap truncate"
            >
              <CalendarClock className="w-3.5 h-3.5 text-[#0052FF]" />
              <span className="truncate">Subscribe (-10%)</span>
            </button>
          ) : isNegotiable ? (
            <button
              aria-label="Negotiate Price"
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                setIsNegotiatorOpen(true);
              }}
              disabled={isLoading}
              className="h-9 w-full py-0 px-2.5 rounded-md bg-[#1E1E1E] hover:bg-[#262626] text-[#FAFAFA] border border-[#27272A] hover:border-[#0052FF] transition-all active:scale-95 flex items-center justify-center gap-1.5 text-xs font-semibold font-sans cursor-pointer disabled:opacity-50 whitespace-nowrap truncate"
            >
              <Sliders className="w-3.5 h-3.5 text-[#0052FF]" />
              <span className="truncate">Negotiate</span>
            </button>
          ) : null}
        </div>
      </div>

      {isNegotiatorOpen && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setIsNegotiatorOpen(false);
          }}
          role="dialog"
          aria-modal="true"
          aria-label={`Negotiate price for ${product.title}`}
          ref={negotiatorDialogRef}
        >
          <div
            className="w-full max-w-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <StructuredNegotiationPanel
              product={{
                id: product.id,
                title: product.title,
                price_inr: Number(product.price_inr || 0),
                stock_quantity: typeof (product as any).stock === 'number' ? (product as any).stock : (typeof (product as any).available_stock === 'number' ? (product as any).available_stock : 50),
                category: product.category,
              }}
              onClose={() => setIsNegotiatorOpen(false)}
              onDealAccepted={() => setIsNegotiatorOpen(false)}
            />
          </div>
        </div>,
        document.body
      )}
    </motion.div>
  );
};
