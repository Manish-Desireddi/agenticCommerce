import type { Metadata } from 'next';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { PageBanner } from '@/components/PageBanner';
import { ShieldCheck, Lock, Eye, Database, FileText } from 'lucide-react';

export const metadata: Metadata = {
  title: 'Privacy Policy | Agentic Commerce Engine',
  description: 'Enterprise privacy and data governance framework adhering strictly to GDPR, India DPDP Act 2023, and cryptographic transactional audit logging standards.',
  alternates: {
    canonical: 'https://agentic-commerce-server.vercel.app/privacy',
  },
  openGraph: {
    title: 'Privacy Policy | Agentic Commerce Engine',
    description: 'How we handle your data and how long we keep it.',
    type: 'website',
    url: 'https://agentic-commerce-server.vercel.app/privacy',
  },
};

export default function PrivacyPage() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast font-sans flex flex-col">
      <main className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 sm:py-8 space-y-8">
        <BreadcrumbNav items={[{ label: 'Privacy Policy' }]} />

        <PageBanner
          title="Privacy Policy & Data Governance"
          description="What we store about you, how search embeddings are used, and how long audit records are kept."
          badgeText="Compliance & Security"
          BadgeIcon={ShieldCheck}
          statsLabel="Standards"
          statsValue="GDPR / DPDP 2023"
        />

        <div className="space-y-6">
          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <Lock className="w-5 h-5 text-blade-primary-accent" />
              1. Principles of Privacy by Design
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              The Agentic Commerce platform processes customer shopping instructions, multi-agent negotiation intents, and financial transaction authorizations strictly within bounded, auditable domains. We adhere to the core principles of data minimization, storage limitation, and cryptographic provenance.
            </p>
          </section>

          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <Database className="w-5 h-5 text-blade-primary-accent" />
              2. Data Collected & Bounded Scope
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              When using the AI Commerce Workbench, we collect:
            </p>
            <ul className="list-disc pl-5 space-y-2 text-xs sm:text-sm text-blade-text-secondary">
              <li><b className="text-blade-text-primary">Natural Language Queries:</b> Used strictly for semantic retrieval against catalog items via cloud embedding vector stores.</li>
              <li><b className="text-blade-text-primary">Transaction Gating Metadata:</b> Order amounts, timestamps, idempotency tokens, and fraud velocity scores stored in append-only audit logs.</li>
              <li><b className="text-blade-text-primary">Zero PII Persistence:</b> We do not persist raw payment credentials, debit/credit cards, or net banking credentials. All payment processing is delegated to PCI-DSS Level 1 compliant gateway SDKs.</li>
            </ul>
          </section>

          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <Eye className="w-5 h-5 text-blade-primary-accent" />
              3. Telemetry & Cookie Preferences
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              We employ essential session storage tokens required to maintain idempotency, prevent replay attacks, and stream live agent telemetry via Server-Sent Events (SSE). Anonymized performance telemetry is only collected when explicit consent is provided. You may alter or revoke your cookie choices at any time from the footer link.
            </p>
          </section>

          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <FileText className="w-5 h-5 text-blade-primary-accent" />
              4. Data Subject Rights & Contact
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              Under the General Data Protection Regulation (GDPR) and the Digital Personal Data Protection Act (DPDP Act 2023), users retain rights of access, rectification, erasure, and data portability. Inquiries or requests for audit trail purging may be directed to our governance team at <span className="font-mono text-blade-primary-accent">manishdesireddi@gmail.com</span>.
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
