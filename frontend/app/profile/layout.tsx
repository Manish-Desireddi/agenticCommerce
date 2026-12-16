import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Your Profile',
  description: 'Your identity, loyalty tier and spend caps.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
