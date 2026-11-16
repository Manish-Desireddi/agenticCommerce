import type { Metadata } from 'next';
import ProductsClient from './ProductsClient';

export const metadata: Metadata = {
  title: 'Vector Product Catalog | Agentic Commerce',
  description: 'Browse catalog items with live stock and fraud checks at checkout.',
  openGraph: {
    title: 'Vector Product Catalog | Agentic Commerce',
    description: 'Browse catalog items with live stock and fraud checks at checkout.',
    type: 'website',
  },
};

export default function ProductsPage() {
  return <ProductsClient />;
}
