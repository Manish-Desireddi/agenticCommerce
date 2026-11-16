/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || ""
  },
  async redirects() {
    return [
      {
        source: '/agents/onboarding',
        destination: '/onboarding',
        permanent: true,
      },
    ];
  },
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: "default-src 'self' https://*.vercel.app; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://*.vercel.app https://vercel.live https://*.razorpay.com https://checkout.razorpay.com https://*.posthog.com https://us-assets.i.posthog.com https://eu-assets.i.posthog.com; script-src-elem 'self' 'unsafe-inline' https://*.vercel.app https://vercel.live https://*.razorpay.com https://checkout.razorpay.com https://*.posthog.com https://us-assets.i.posthog.com https://eu-assets.i.posthog.com; style-src 'self' 'unsafe-inline' https://*.vercel.app https://fonts.googleapis.com; style-src-elem 'self' 'unsafe-inline' https://*.vercel.app https://fonts.googleapis.com; img-src 'self' data: blob: https: https://*.vercel.app https://*.razorpay.com; font-src 'self' data: https://*.vercel.app https://fonts.gstatic.com; connect-src 'self' https://*.vercel.app https://vercel.live https://agentic-commerce-server.onrender.com https://*.onrender.com https://*.razorpay.com https://lumberjack.razorpay.com https://openrouter.ai https://*.supabase.co wss://*.supabase.co https://*.posthog.com https://us.i.posthog.com https://eu.i.posthog.com https://us-assets.i.posthog.com https://eu-assets.i.posthog.com https://*.sentry.io https://*.ingest.sentry.io https://*.ingest.us.sentry.io; frame-src 'self' https://vercel.live https://*.razorpay.com https://api.razorpay.com https://checkout.razorpay.com; object-src 'none';"
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff'
          },
          {
            key: 'X-Frame-Options',
            value: 'DENY'
          },
          {
            key: 'X-XSS-Protection',
            value: '1; mode=block'
          }
        ],
      },
    ]
  },
};

module.exports = nextConfig;
