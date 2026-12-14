/**
 * GST slab resolver mirroring services/tax_engine.get_gst_rate, so the checkout preview agrees with the
 * product page and the invoice the server issues. Keep the two in step.
 */
const FIVE = ['dairy', 'milk', 'bakery', 'bread', 'grocery', 'groceries', 'staple', 'beverage', 'cooking', 'food', 'snack'];
const TWELVE = [
  'apparel', 'fashion', 'clothing', 'denim', 'jeans', 'shirt', 'trouser', 'jacket', 'footwear', 'shoe',
  'sneaker', 'ethnic', 'formal', 'streetwear', 'outerwear', 'winterwear',
];

export function getGstRate(category?: string | null): number {
  const cat = (category || '').trim().toLowerCase();
  if (!cat) return 0.18;
  if (FIVE.some((k) => cat.includes(k))) return 0.05;
  if (TWELVE.some((k) => cat.includes(k)) && !['wearable', 'smart', 'tech'].some((k) => cat.includes(k))) return 0.12;
  return 0.18;
}

export interface GstSlabLine {
  /** Slab rate as a fraction, e.g. 0.05 */
  rate: number;
  taxableBase: number;
  gst: number;
}

/** Tax-inclusive split of line totals into per-slab taxable value and GST. */
export function splitInclusiveGst(lines: Array<{ total: number; category?: string | null }>): GstSlabLine[] {
  const bySlab = new Map<number, GstSlabLine>();
  for (const line of lines) {
    const rate = getGstRate(line.category);
    const base = Math.round((line.total / (1 + rate)) * 100) / 100;
    const entry = bySlab.get(rate) || { rate, taxableBase: 0, gst: 0 };
    entry.taxableBase = Math.round((entry.taxableBase + base) * 100) / 100;
    entry.gst = Math.round((entry.gst + (line.total - base)) * 100) / 100;
    bySlab.set(rate, entry);
  }
  return Array.from(bySlab.values()).sort((a, b) => a.rate - b.rate);
}
