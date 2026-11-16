'use client';

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ProductCard } from '@/components/ProductCard';
import { useCart } from '@/context/CartContext';
import type { Product } from '@/types/workbench.types';

export const RecentlyViewed = ({
  currentProductId,
  currentProduct
}: {
  currentProductId: string;
  currentProduct: any;
}) => {
  const router = useRouter();
  const { addToCart } = useCart();
  const [recent, setRecent] = useState<Product[]>([]);

  useEffect(() => {
    try {
      const stored = localStorage.getItem('agentic_recent_products');
      let history: Product[] = stored ? JSON.parse(stored) : [];
      
      // Remove current if exists, then unshift
      history = history.filter(p => p.id !== currentProductId);
      
      const toStore: Product = {
        id: currentProduct.id,
        title: currentProduct.title,
        price_inr: currentProduct.price_inr,
        category: currentProduct.category,
        description: currentProduct.description || '',
        brand: currentProduct.brand,
        in_stock: typeof currentProduct.in_stock === 'boolean' ? currentProduct.in_stock : true,
      };
      
      history.unshift(toStore);
      
      // Keep up to 8 recent in storage
      if (history.length > 8) history.pop();
      
      localStorage.setItem('agentic_recent_products', JSON.stringify(history));
      // Display recently viewed excluding active currentProductId, max 3 to fit 3-col grid
      setRecent(history.filter(p => p.id !== currentProductId).slice(0, 3));
    } catch (e) {
      console.error(e);
    }
  }, [currentProductId, currentProduct]);

  if (recent.length === 0) return null;

  return (
    <div className="mt-8 border-t border-[#27272A] pt-8">
      <h3 className="text-xs font-bold text-[#FAFAFA] mb-4 font-mono uppercase tracking-wider">Recently Viewed Items</h3>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
        {recent.map(p => (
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
