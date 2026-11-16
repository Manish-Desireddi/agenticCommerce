'use client';

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Network } from 'lucide-react';
import { getApiEndpoint } from '@/utils/apiConfig';
import { ProductCard } from '@/components/ProductCard';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';
import { useCart } from '@/context/CartContext';
import type { Product } from '@/types/workbench.types';

export const CrossSells = ({ productId, category }: { productId: string; category?: string }) => {
  const router = useRouter();
  const { addToCart } = useCart();
  const [crossSells, setCrossSells] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!productId) {
      setLoading(false);
      return;
    }

    const fetchCrossSells = async () => {
      try {
        const catQuery = category && category !== 'all' ? `&category=${encodeURIComponent(category)}` : '';
        const endpoint = getApiEndpoint(`/commerce/catalog?limit=6${catQuery}`);
        const res = await fetch(endpoint);
        if (!res.ok) throw new Error("Catalog fetch error");
        const data = await res.json();
        const items = data?.items || data?.products || [];
        const filtered = items.filter((p: any) => p.id !== productId).slice(0, 3);
        setCrossSells(filtered);
      } catch (err) {
        console.error("CrossSells fetch error:", err);
        setCrossSells([]);
      } finally {
        setLoading(false);
      }
    };

    fetchCrossSells();
  }, [productId, category]);

  if (loading) {
    return (
      <div className="mt-8 border-t border-[#27272A] pt-6">
        <div className="flex items-center gap-2 mb-1 text-blade-primary-dark">
          <Network className="w-5 h-5 text-[#0052FF]" />
          <h3 className="text-lg font-bold font-sans text-[#FAFAFA]">Frequently Bought Together</h3>
        </div>
        <p className="text-xs text-[#71717A] mb-5 font-mono">Related items</p>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          <ShimmerSkeleton variant="card" />
          <ShimmerSkeleton variant="card" />
          <ShimmerSkeleton variant="card" />
        </div>
      </div>
    );
  }

  if (crossSells.length === 0) return null;

  return (
    <div className="mt-8 border-t border-[#27272A] pt-6">
      <div className="flex items-center gap-2 mb-1 text-blade-primary-dark">
        <Network className="w-5 h-5 text-[#0052FF]" />
        <h3 className="text-lg font-bold font-sans text-[#FAFAFA]">Frequently Bought Together</h3>
      </div>
      <p className="text-xs text-[#71717A] mb-5 font-mono">Related items</p>
      
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
        {crossSells.map((p) => (
          <ProductCard
            key={p.id}
            product={p}
            onCheckout={(prod) => router.push(`/checkout?productId=${prod.id}`)}
            onAddToCart={(prod) => addToCart(prod as any)}
          />
        ))}
      </div>
    </div>
  );
};
