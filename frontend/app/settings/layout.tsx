import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Settings & Cloud LLM',
  description: 'Model, OpenRouter key and spend limits.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
