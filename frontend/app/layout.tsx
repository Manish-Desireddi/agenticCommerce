import type { Metadata } from 'next'
import Script from 'next/script'
import './globals.css'
import { AppShell } from '@/components/AppShell'

export const metadata: Metadata = {
  metadataBase: new URL('https://agentic-commerce-server.vercel.app'),
  title: {
    default: 'Agentic Commerce',
    template: '%s | Agentic Commerce',
  },
  description: 'Shop with agents that negotiate prices, split payments, and handle returns.',
  alternates: {
    canonical: '/',
  },
  openGraph: {
    title: 'Agentic Commerce',
    description: 'Shop with agents that negotiate prices, split payments, and handle returns.',
    url: 'https://agentic-commerce-server.vercel.app',
    siteName: 'Agentic Commerce',
    locale: 'en_IN',
    type: 'website',
    images: [
      {
        url: '/opengraph-image',
        width: 1200,
        height: 630,
        alt: 'Agentic Commerce',
      },
    ],
  },
  twitter: {
    card: 'summary_large_image',
    title: 'Agentic Commerce',
    description: 'Shop with agents that negotiate prices, split payments, and handle returns.',
    images: ['/opengraph-image'],
  },
  icons: {
    icon: '/icon.svg',
  },
}

const organizationSchema = {
  '@context': 'https://schema.org',
  '@type': 'Organization',
  name: 'Agentic Commerce',
  url: 'https://agentic-commerce-server.vercel.app',
  logo: 'https://agentic-commerce-server.vercel.app/icon.svg',
  description: 'Shop with agents that negotiate prices, split payments, and handle returns.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <html lang="en">
      <head>
        <meta charSet="utf-8" />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(organizationSchema) }}
        />
      </head>
      <body className="antialiased font-sans bg-blade-canvas-bg text-blade-text-primary min-h-screen min-h-dvh flex flex-col selection:bg-blade-primary-accent selection:text-white overflow-x-hidden overflow-x-clip">
        <Script src="https://checkout.razorpay.com/v1/checkout.js" strategy="lazyOnload" />
        <AppShell>
          {children}
        </AppShell>
      </body>
    </html>
  )
}
