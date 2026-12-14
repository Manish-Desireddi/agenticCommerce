import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Returns, Refunds & Warranty',
  description: 'File a return or claim and see the policy decision.',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
