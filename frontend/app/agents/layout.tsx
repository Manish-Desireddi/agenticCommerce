import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Agent Swarm Trace',
  description: 'Live multi-agent task routing and message bus.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
