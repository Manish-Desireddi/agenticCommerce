import React from 'react';
import { Milk, Shirt, Watch, Zap, Cpu, Croissant, Package, Headphones } from 'lucide-react';

const ICONS: Array<[RegExp, React.ComponentType<{ className?: string }>]> = [
  [/dairy|milk/i, Milk],
  [/bakery|bread/i, Croissant],
  [/apparel|fashion|denim|wear(?!able)/i, Shirt],
  [/wearable|watch/i, Watch],
  [/power|charg|battery/i, Zap],
  [/audio|earbud|headphone/i, Headphones],
  [/electronic|tech|storage|peripheral/i, Cpu],
];

interface ProductVisualProps {
  title: string;
  category?: string;
  imageUrl?: string;
  className?: string;
}

/**
 * Real product photo when the catalog has one; otherwise a neutral category tile. The catalog currently ships no
 * image URLs, and a placeholder photo would misrepresent the item, so the tile says what the product is, not how
 * it looks.
 */
export const ProductVisual: React.FC<ProductVisualProps> = ({ title, category, imageUrl, className = '' }) => {
  if (imageUrl) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={imageUrl} alt={title} loading="lazy" decoding="async" className={`object-contain bg-[#0A0A0A] ${className}`} />
    );
  }
  const Icon = (ICONS.find(([re]) => re.test(`${category || ''} ${title}`)) || [null, Package])[1];
  return (
    <div
      role="img"
      aria-label={`${category || 'Product'} item`}
      className={`flex items-center justify-center bg-[#0A0A0A] border border-[#27272A] text-[#0052FF] ${className}`}
    >
      <Icon className="w-1/3 h-1/3 max-w-12 max-h-12" />
    </div>
  );
};
