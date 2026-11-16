import { ImageResponse } from 'next/og';

export const alt = 'Agentic Commerce';
export const size = {
  width: 1200,
  height: 630,
};
export const contentType = 'image/png';

export default function Image() {
  return new ImageResponse(
    (
      <div
        style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          padding: '64px',
          backgroundColor: '#0A0A0A',
          color: '#FAFAFA',
          fontFamily: 'sans-serif',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
          <svg
            width="48"
            height="48"
            viewBox="0 0 500 500"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
          >
            <rect width="500" height="500" rx="90" fill="#0052FF" />
            <line x1="40" y1="180" x2="180" y2="155" stroke="#FFFFFF" strokeWidth="8" strokeLinecap="round" opacity="0.9" />
            <line x1="60" y1="240" x2="220" y2="208" stroke="#FFFFFF" strokeWidth="12" strokeLinecap="round" opacity="0.95" />
            <line x1="45" y1="310" x2="190" y2="284" stroke="#FFFFFF" strokeWidth="8" strokeLinecap="round" opacity="0.9" />
            <polygon points="155,140 340,110 315,275 180,290" fill="#141414" stroke="#FFFFFF" strokeWidth="10" strokeLinejoin="round" />
            <polygon points="340,110 425,135 395,290 315,275" fill="#1E1E1E" stroke="#FFFFFF" strokeWidth="10" strokeLinejoin="round" />
            <line x1="190" y1="134" x2="210" y2="287" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <line x1="235" y1="126" x2="245" y2="283" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <line x1="280" y1="119" x2="278" y2="280" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <line x1="322" y1="113" x2="310" y2="276" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <line x1="365" y1="120" x2="345" y2="281" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <line x1="395" y1="128" x2="372" y2="286" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" />
            <path d="M 155 140 L 110 120" stroke="#FFFFFF" strokeWidth="14" strokeLinecap="round" />
            <line x1="165" y1="345" x2="380" y2="355" stroke="#FFFFFF" strokeWidth="14" strokeLinecap="round" />
            <line x1="180" y1="290" x2="165" y2="345" stroke="#FFFFFF" strokeWidth="13" strokeLinecap="round" />
            <circle cx="175" cy="380" r="24" fill="#0A0A0A" stroke="#FFFFFF" strokeWidth="8" />
            <circle cx="175" cy="380" r="8" fill="#FFFFFF" />
            <circle cx="280" cy="385" r="26" fill="#0A0A0A" stroke="#FFFFFF" strokeWidth="8" />
            <circle cx="280" cy="385" r="9" fill="#FFFFFF" />
          </svg>
          <div
            style={{
              fontSize: '24px',
              fontWeight: 700,
              letterSpacing: '-0.02em',
              color: '#FAFAFA',
            }}
          >
            AGENTIC COMMERCE
          </div>
          <div
            style={{
              padding: '6px 14px',
              borderRadius: '9999px',
              backgroundColor: '#1E1E1E',
              border: '1px solid #27272A',
              fontSize: '13px',
              fontWeight: 600,
              color: '#FAFAFA',
              letterSpacing: '0.05em',
            }}
          >
            PRODUCTION ENGINE
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '18px', maxWidth: '960px' }}>
          <div
            style={{
              fontSize: '56px',
              fontWeight: 800,
              lineHeight: 1.1,
              letterSpacing: '-0.03em',
              color: '#FAFAFA',
            }}
          >
            Agents that negotiate, split payments and settle returns
          </div>
          <div
            style={{
              fontSize: '22px',
              color: '#A1A1AA',
              lineHeight: 1.4,
            }}
          >
            Hybrid pgvector + FTS catalog discovery, bilateral price negotiation, 3-tranche milestone checkout, and zero-mock post-purchase resolution.
          </div>
        </div>

        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '32px',
            paddingTop: '24px',
            borderTop: '1px solid #27272A',
            width: '100%',
          }}
        >
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            <span style={{ fontSize: '13px', color: '#71717A', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Catalog Scale
            </span>
            <span style={{ fontSize: '20px', fontWeight: 700, color: '#FAFAFA' }}>
              10,032 Verified SKUs
            </span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            <span style={{ fontSize: '13px', color: '#71717A', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Retrieval SLA
            </span>
            <span style={{ fontSize: '20px', fontWeight: 700, color: '#FAFAFA' }}>
              &lt; 50ms P95 Latency
            </span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            <span style={{ fontSize: '13px', color: '#71717A', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Multi-Agent Architecture
            </span>
            <span style={{ fontSize: '20px', fontWeight: 700, color: '#FAFAFA' }}>
              6 specialist agents
            </span>
          </div>
        </div>
      </div>
    ),
    {
      ...size,
    }
  );
}
