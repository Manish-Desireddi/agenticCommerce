# Security Policy

## Supported Versions

Security updates and patches are actively applied to the following release tracks:

| Version | Supported          |
| ------- | ------------------ |
| 1.0.x   | :white_check_mark: |
| < 1.0   | :x:                |

---

## Reporting a Vulnerability

If you discover a security vulnerability within the Agentic Commerce Engine, please disclose it responsibly. Do not open public GitHub issues for security vulnerabilities.

Please email vulnerability details to:
`manishdesireddi@gmail.com` (or reach out privately via GitHub Security Advisories).

Include the following details in your report:
- Type of vulnerability (e.g. authentication bypass, prompt injection, RLS leak).
- Step-by-step reproduction instructions or proof-of-concept payload.
- Affected components or endpoints.
- Potential impact on tenant data or transactional integrity.

We commit to acknowledging your report within 48 hours and providing a coordinated remediation timeline.

---

## Security Architecture Principles

- **Signed JWT Identity**: Caller identity is derived exclusively from cryptographically verified Bearer JWT tokens (`AuthenticatedIdentity`). Untrusted request body identity fields are strictly discarded.
- **Fail-Closed Statutory Firewall**: Post-purchase warranty and return adjudications pass through a deterministic statutory firewall that bounds concessions and fails closed to human review on anomaly or timeout.
- **PII Scrubbing**: Prompt proxies scrub personally identifiable information (emails, phone numbers, addresses) prior to dispatching queries to external model providers.
- **Strict Row-Level Security (RLS)**: User-scoped database tables (`orders`, `carts`, `mandates`, `audit_trail`, `user_settings`) enforce tenant separation via authenticated identity constraints.
