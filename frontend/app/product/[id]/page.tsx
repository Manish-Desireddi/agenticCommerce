import { ProductVisual } from '@/components/ProductVisual';
import React from 'react';
import Link from 'next/link';
import { notFound, redirect } from 'next/navigation';
import { AgentCheckoutButton } from '@/components/checkout/AgentCheckoutButton';
import { RecentlyViewed } from '@/components/RecentlyViewed';
import { CrossSells } from '@/components/CrossSells';
import { StockValidator } from '@/components/StockValidator';
import { PolicyModalButton } from '@/components/PolicyModalButton';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { ProductTelemetryHUD } from '@/components/ProductTelemetryHUD';
import { 
  ShieldCheck, 
  Layers, 
  Cpu, 
  ArrowLeft, 
  CheckCircle2, 
  Activity,
  Compass,
  Database
} from 'lucide-react';
import { getApiEndpoint } from '@/utils/apiConfig';
import { formatINR } from '@/utils/formatters';

interface PageProps {
  params: Promise<{ id: string }>;
  searchParams?: Promise<{ [key: string]: string | string[] | undefined }>;
}

async function fetchProductData(productId: string) {
  try {
    const endpoint = getApiEndpoint(`/commerce/product/${productId}`);
    const res = await fetch(endpoint, {
      cache: 'no-store',
      headers: {
        'x-api-key': process.env.NEXT_PUBLIC_API_KEY || ''
      }
    });

    if (!res.ok) {
      if (res.status === 404) return null;
      throw new Error(`Failed to fetch product: ${res.status}`);
    }

    return await res.json();
  } catch (error) {
    console.error('Error loading product detail:', error);
    return null;
  }
}

export async function generateMetadata({ params }: PageProps) {
  const { id } = await params;
  const data = await fetchProductData(id);

  if (!data?.product) {
    return {
      title: 'Product Not Found',
      description: 'The requested product could not be located in the catalog.'
    };
  }

  return {
    title: data.product.title,
    description: data.product.description || 'Enterprise agentic commerce product details.'
  };
}

export default async function ProductDetailPage({ params, searchParams }: PageProps) {
  const { id } = await params;
  const sParams = await searchParams;
  
  if (sParams?.action === 'checkout') {
    redirect(`/checkout?productId=${id}`);
  }

  const data = await fetchProductData(id);

  if (!data || !data.product) {
    notFound();
  }

  const { product, agent_confidence } = data;
  const price = Number(product.price_inr || 0);
  const category = (product.category || '').toLowerCase();
  const isPerishable =
    category.includes('dairy') ||
    category.includes('grocer') ||
    category.includes('fresh') ||
    category.includes('bakery') ||
    category.includes('beverage');

  return (
    <div className="min-h-screen bg-blade-canvas-elevated text-blade-text-primary">
      
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Breadcrumb Navigation */}
        <BreadcrumbNav
          items={[
            { label: 'Catalog', href: '/products' },
            { label: product.category, href: `/products?category=${encodeURIComponent(product.category)}` },
            { label: product.title },
          ]}
        />

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          {/* Left Column: Product Overview, Detailed Specs & Statutory Compliance (7 Cols) */}
          <div className="lg:col-span-7 space-y-6">
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-6">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-[11px] font-bold uppercase tracking-wider px-2.5 py-1 rounded-[4px] bg-[#1E1E1E] text-[#0052FF] border border-[#27272A] font-mono">
                    {product.category}
                  </span>
                  {product.brand && (
                    <span className="text-[11px] font-semibold px-2.5 py-1 rounded-[4px] bg-[#1E1E1E] text-blade-text-primary border border-[#27272A] font-mono">
                      {product.brand}
                    </span>
                  )}
                  {isPerishable ? (
                    <span className="text-2xs font-mono text-[#A1A1AA] bg-[#1E1E1E] border border-[#27272A] px-2 py-0.5 rounded-[4px] flex items-center gap-1">
                      ⚡ 10-Min Fast Dispatch
                    </span>
                  ) : (
                    <span className="text-2xs font-mono text-[#A1A1AA] bg-[#1E1E1E] border border-[#27272A] px-2 py-0.5 rounded-[4px] flex items-center gap-1">
                      📦 2-3 Day Express Shipping
                    </span>
                  )}
                </div>
                <span className="text-xs font-mono text-blade-text-muted">Product ID: {(product.sku || product.id).slice(-8).toUpperCase()}</span>
              </div>

              <ProductVisual
                title={product.title}
                category={product.category}
                imageUrl={(product as { image_url?: string }).image_url}
                className="w-full h-40 rounded-lg"
              />

              <div>
                <h1 className="text-2xl sm:text-3xl font-extrabold text-blade-text-primary tracking-tight mb-3">
                  {product.title}
                </h1>
                <p className="text-sm text-blade-text-muted leading-relaxed">
                  {product.description}
                </p>
              </div>

              {/* Product Specifications & Supply Chain Compliance Matrix */}
              <div className="pt-4 border-t border-[#27272A] space-y-3">
                <h3 className="text-xs font-bold uppercase font-mono text-blade-text-primary tracking-wider flex items-center gap-2">
                  <Layers className="w-4 h-4 text-blade-primary-accent" />
                  Product Specifications & Statutory Compliance
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                  <div className="p-3 rounded-[6px] bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">HSN / SAC Code</span>
                    <span className="font-mono font-bold text-blade-text-primary">
                      {product.hsn_code || (isPerishable ? '0401' : '8471')}
                    </span>
                  </div>
                  <div className="p-3 rounded-md bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">Tax Status</span>
                    <span className="font-mono font-bold text-[#FAFAFA]">
                      GST Included ({isPerishable ? '5%' : '18%'})
                    </span>
                  </div>
                  <div className="p-3 rounded-md bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">Warranty Coverage</span>
                    <span className="font-mono font-bold text-blade-text-primary">
                      {isPerishable ? '24-Hour Freshness' : '30-Day Replacement'}
                    </span>
                  </div>
                  <div className="p-3 rounded-md bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">Authenticity</span>
                    <span className="font-mono font-bold text-[#FAFAFA] flex items-center gap-1">
                      <CheckCircle2 className="w-3.5 h-3.5 text-[#0052FF]" /> 100% Genuine
                    </span>
                  </div>
                  <div className="p-3 rounded-md bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">Fulfillment</span>
                    <span className="font-mono font-bold text-blade-text-primary">
                      {isPerishable ? 'Quick Commerce Hub' : 'Surface Express'}
                    </span>
                  </div>
                  <div className="p-3 rounded-md bg-[#1E1E1E] border border-[#27272A]">
                    <span className="text-[10px] font-mono text-blade-text-muted block">Settlement Model</span>
                    <span className="font-mono font-bold text-[#FAFAFA]">
                      Instant Razorpay S2S
                    </span>
                  </div>
                </div>
              </div>

              {/* Delivery Guarantees */}
              <div className="p-3.5 rounded-md bg-[#1E1E1E] border border-[#27272A] flex items-center justify-between text-xs">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-[#0052FF] shrink-0" />
                  <span className="text-[#FAFAFA] font-medium">
                    {isPerishable
                      ? 'Guaranteed cold-chain delivery with zero spoilage warranty.'
                      : 'Covered under statutory manufacturer warranty and Agentic Commerce buyer protection.'}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Right Column: Pricing, Live Stock & Purchase / Mandate Actions (5 Cols) */}
          <div className="lg:col-span-5 space-y-6">
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-6">
              <div className="space-y-1">
                <span className="text-xs text-blade-text-muted block font-mono">Merchant price</span>
                <div className="flex items-baseline gap-2">
                  <span className="text-3xl sm:text-4xl font-black text-blade-text-primary font-mono tracking-tight tabular-nums">
                    ₹{formatINR(price)}
                  </span>
                  <span className="text-xs font-mono text-white bg-[#059669] px-2 py-0.5 rounded border border-transparent font-bold">
                    GST Included
                  </span>
                </div>
              </div>

              <div className="pt-4 border-t border-[#27272A]">
                <StockValidator
                  productId={product.id}
                  initialStock={typeof product.stock === 'number' ? product.stock : (typeof product.available_stock === 'number' ? product.available_stock : undefined)}
                  initialInStock={typeof product.in_stock === 'boolean' ? product.in_stock : (typeof product.stock === 'number' ? product.stock > 0 : true)}
                />
              </div>

              <div className="pt-2 space-y-3">
                <AgentCheckoutButton
                  productId={product.id}
                  productTitle={product.title}
                  amountInr={price}
                  category={product.category}
                  stock={typeof product.stock === 'number' ? product.stock : (typeof product.available_stock === 'number' ? product.available_stock : 50)}
                />
                <PolicyModalButton product={product} />
              </div>

              <div className="pt-4 border-t border-[#27272A] text-[11px] font-mono text-blade-text-muted space-y-1.5">
                <div className="flex items-center gap-1.5 text-[#71717A]">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#FAFAFA]" />
                  <span>Pay with Razorpay (test mode, no real money)</span>
                </div>
                <div className="flex items-center gap-1.5 text-[#71717A]">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#FAFAFA]" />
                  <span>Eligible for the 10% recurring order discount</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Developer Telemetry HUD (Gated strictly behind ?debug=1) */}
        {sParams?.debug === '1' && (
          <div className="pt-6 border-t border-[#27272A]">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-mono text-blade-text-muted">
                Developer Mode Active: Inspecting vector embeddings & agent confidence HUD
              </span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#0052FF] text-white border border-transparent font-bold">
                debug=1
              </span>
            </div>
            <ProductTelemetryHUD productId={product.id} initialConfidence={agent_confidence} />
          </div>
        )}

        <div className="space-y-6 pb-6">
          <CrossSells productId={product.id} category={product.category} />
          <RecentlyViewed currentProductId={product.id} currentProduct={product} />
        </div>
      </main>
    </div>
  );
}
