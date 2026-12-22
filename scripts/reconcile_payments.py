"""Reconcile captured Razorpay payments against the order ledger.

Dry-run by default: prints what it would do. Pass --apply to create missing orders, settle stuck ones and
refund captures that cannot be fulfilled or were charged twice. Safe to schedule (cron, Render cron job):
overlapping runs re-read the gateway before every refund.

Exit codes: 0 clean or all actions applied; 1 findings need a human (REVIEW_* or a failed apply);
2 gateway credentials missing; 3 database or gateway error.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def run(args: argparse.Namespace) -> int:
    try:
        from core.config import settings
        from services.payment_provider import payment_provider
        from services.payment_reconciliation import reconcile_payments, summarise
    except Exception as exc:
        # Production settings refuse to load without gateway keys; report that instead of a traceback.
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if payment_provider._client is None or "YourKey" in (settings.razorpay_key_id or ""):
        print("RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not configured; nothing was checked.", file=sys.stderr)
        return 2
    try:
        report = await reconcile_payments(
            payment_provider,
            lookback_s=int(args.hours * 3600),
            grace_s=int(args.grace_minutes * 60),
            apply=args.apply,
        )
    except Exception as exc:
        print(f"Reconciliation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    for line in summarise(report):
        print(line)
    if not args.apply and report.findings:
        print("Dry run; re-run with --apply to act on the findings above.")
    return 1 if report.needs_review else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="act on findings (default: report only)")
    parser.add_argument("--hours", type=float, default=48.0, help="gateway lookback window in hours (default 48)")
    parser.add_argument("--grace-minutes", type=float, default=30.0,
                        help="skip payments newer than this, so live checkouts are not raced (default 30)")
    sys.exit(asyncio.run(run(parser.parse_args())))
