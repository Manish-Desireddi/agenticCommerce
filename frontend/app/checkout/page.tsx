import type { Metadata } from 'next';
import CheckoutClient from './CheckoutClient';

export const metadata: Metadata = {
  title: 'Checkout | Agentic Commerce',
  description: 'Check out with a fraud and spend-limit review before payment.',
  openGraph: {
    title: 'Checkout | Agentic Commerce',
    description: 'Check out with a fraud and spend-limit review before payment.',
    type: 'website',
  },
};

export default function CheckoutPage() {
  return <CheckoutClient />;
}
