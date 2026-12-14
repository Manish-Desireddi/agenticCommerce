import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Documentation',
  description: 'How the agentic commerce demo is built.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
