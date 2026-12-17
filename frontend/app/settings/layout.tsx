import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Settings & AI model',
  description: 'Pick a free AI model and review your spend limits.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
