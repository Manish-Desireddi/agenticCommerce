import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'How It Works',
  description: 'A plain-language guide to how the shopping agents work.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
