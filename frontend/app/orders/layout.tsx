import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'My Orders',
  description: 'Your orders, delivery tracking, GST invoices and returns.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
