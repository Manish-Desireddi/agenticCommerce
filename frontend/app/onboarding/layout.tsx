import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'How It Works',
  description: 'A guided tour of agent-driven shopping.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
