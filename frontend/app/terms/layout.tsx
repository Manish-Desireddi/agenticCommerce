import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Terms of Service',
  description: 'Terms for using this demo storefront.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
