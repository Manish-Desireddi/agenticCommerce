/**
 * Shared Indian Rupee (INR) currency formatter.
 * Strictly guarantees two decimal places (e.g., ₹1,27,825.20, ₹5,116.33).
 */
export function formatINR(amount: number | string | undefined | null): string {
  if (amount === undefined || amount === null) return '0.00';
  const num = typeof amount === 'number' ? amount : parseFloat(String(amount).replace(/[^0-9.-]+/g, ''));
  if (isNaN(num)) return '0.00';
  return num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}
