from typing import Dict, Any, Optional
from core.telemetry import ExecutionTimer, log_debug_telemetry

GST_SLABS = {
    "Quick Commerce - Dairy": 0.05,
    "Dairy": 0.05,
    "Grocery Staples": 0.05,
    "Grocery": 0.05,
    "Groceries": 0.05,
    "Cooking Essentials": 0.05,
    "Bakery & Breakfast": 0.05,
    "Bakery": 0.05,
    "Beverages": 0.05,
    "Snacks & Dairy": 0.05,
    "Fashion Apparel": 0.12,
    "Apparel": 0.12,
    "Fashion": 0.12,
    "Ethnic Wear": 0.12,
    "Formal Wear": 0.12,
    "Streetwear": 0.12,
    "Outerwear": 0.12,
    "Winterwear": 0.12,
    "Footwear": 0.12,
    "Tech Accessories": 0.18,
    "Electronics": 0.18,
    "Wearables": 0.18,
    "Power & Charging": 0.18,
    "Power": 0.18,
    "Mobile Accessories": 0.18,
    "Storage & Memory": 0.18,
    "Peripherals": 0.18,
    "Cables & Adapters": 0.18
}

HSN_CODES = {
    "Quick Commerce - Dairy": "0401",
    "Dairy": "0401",
    "Grocery Staples": "1006",
    "Grocery": "1006",
    "Cooking Essentials": "1507",
    "Snacks & Dairy": "1905",
    "Beverages": "2202",
    "Bakery & Breakfast": "1905",
    "Bakery": "1905",
    "Fashion Apparel": "6109",
    "Apparel": "6109",
    "Fashion": "6109",
    "Ethnic Wear": "6204",
    "Formal Wear": "6203",
    "Streetwear": "6109",
    "Outerwear": "6201",
    "Winterwear": "6101",
    "Footwear": "6403",
    "Tech Accessories": "8471",
    "Electronics": "8471",
    "Wearables": "8517",
    "Power & Charging": "8504",
    "Power": "8504",
    "Mobile Accessories": "8517",
    "Storage & Memory": "8523",
    "Peripherals": "8471",
    "Cables & Adapters": "8544"
}


_NORMALIZED_GST_SLABS = {k.strip().lower(): v for k, v in GST_SLABS.items()}
_NORMALIZED_HSN_CODES = {k.strip().lower(): v for k, v in HSN_CODES.items()}


def get_gst_rate(category: str) -> float:
    """Canonical case-insensitive statutory GST rate resolver with O(1) dictionary precedence."""
    if not category:
        return 0.18
    cat = category.strip().lower()

    # O(1) direct dictionary lookup
    if cat in _NORMALIZED_GST_SLABS:
        return _NORMALIZED_GST_SLABS[cat]

    # 5% Slab: Dairy, Bakery, Grocery, Staples, Cooking Essentials, Beverages, Food
    if any(k in cat for k in [
        "dairy", "milk", "bakery", "bread", "grocery", "groceries",
        "staple", "beverage", "cooking", "food", "snack"
    ]):
        return 0.05

    # 12% Slab: Apparel, Fashion, Clothing, Denim, Footwear, Outerwear, Winterwear
    if any(k in cat for k in [
        "apparel", "fashion", "clothing", "denim", "jeans", "shirt",
        "trouser", "jacket", "footwear", "shoe", "sneaker", "ethnic", "formal", "streetwear",
        "outerwear", "winterwear"
    ]) and not any(k in cat for k in ["wearable", "smart", "tech"]):
        return 0.12

    # 18% Slab: Electronics, Power, Wearables, Hardware, Default
    return 0.18


def get_hsn_code(category: str) -> str:
    """Canonical HSN code resolver based on statutory category classification with O(1) dictionary precedence."""
    if not category:
        return "8471"
    cat = category.strip().lower()

    # O(1) direct dictionary lookup
    if cat in _NORMALIZED_HSN_CODES:
        return _NORMALIZED_HSN_CODES[cat]

    if any(k in cat for k in ["dairy", "milk"]):
        return "0401"
    if any(k in cat for k in ["bakery", "bread", "snack"]):
        return "1905"
    if any(k in cat for k in ["grocery", "staple"]):
        return "1006"
    if any(k in cat for k in ["cooking"]):
        return "1507"
    if any(k in cat for k in ["beverage"]):
        return "2202"
    if any(k in cat for k in ["winterwear"]):
        return "6101"
    if any(k in cat for k in ["outerwear", "jacket", "coat", "anorak"]):
        return "6201"
    if any(k in cat for k in ["apparel", "clothing", "fashion", "denim", "streetwear", "shirt"]):
        return "6109"
    if any(k in cat for k in ["formal", "trouser"]):
        return "6203"
    if any(k in cat for k in ["ethnic"]):
        return "6204"
    if any(k in cat for k in ["footwear", "shoe", "sneaker"]):
        return "6403"
    if any(k in cat for k in ["power", "charging", "battery"]):
        return "8504"
    if any(k in cat for k in ["wearable", "mobile", "earbud", "headphone"]):
        return "8517"
    if any(k in cat for k in ["storage", "memory", "ssd", "nvme"]):
        return "8523"
    if any(k in cat for k in ["cable", "adapter", "wire"]):
        return "8544"
    if any(k in cat for k in ["peripheral", "display", "monitor", "keyboard", "mouse"]):
        return "8471"
    return "8471"


class GSTTaxEngine:
    """Calculates statutory Indian GST tax components (CGST, SGST, IGST) and Agentic Commerce gateway MDR fees."""
    def __init__(self, agentic_commerce_mdr_rate: float = 0.02) -> None:
        self.agentic_commerce_mdr_rate = agentic_commerce_mdr_rate
        self.seller_gstin = "29AAACG0548P1Z8"
        self.seller_name = "Agentic Commerce Technologies Pvt Ltd"
        self.seller_address = "Indiranagar, Bangalore, Karnataka - 560038"

    def calculate_invoice_breakdown(
        self,
        base_amount_inr: float = 0.0,
        total_amount_inr: Optional[float] = None,
        category: str = "Tech Accessories",
        is_inter_state: bool = False,
        order_id: str = "ord_live_default",
        buyer_state: str = "KA",
        seller_state: str = "KA",
        tax_inclusive: bool = True
    ) -> Dict[str, Any]:
        with ExecutionTimer("gst_tax_calculation"):
            inter_state = is_inter_state or (buyer_state.upper() != seller_state.upper())
            rate = get_gst_rate(category)
            hsn = get_hsn_code(category)

            # Standard Indian retail tax-inclusive calculation by default
            if tax_inclusive is not False:
                gross_total = round(float(total_amount_inr if total_amount_inr is not None else base_amount_inr), 2)
                taxable_base = round(gross_total / (1.0 + rate), 2)
                tax_amount = round(gross_total - taxable_base, 2)
            else:
                taxable_base = round(float(base_amount_inr), 2)
                tax_amount = round(taxable_base * rate, 2)
                gross_total = round(taxable_base + tax_amount, 2)

            cgst = round(tax_amount / 2.0, 2) if not inter_state else 0.0
            sgst = round(tax_amount - cgst, 2) if not inter_state else 0.0
            igst = tax_amount if inter_state else 0.0

            # Agentic Commerce 2% Gateway Fee + 18% GST on Fee
            gateway_fee = round(gross_total * self.agentic_commerce_mdr_rate, 2)
            gateway_gst = round(gateway_fee * 0.18, 2)
            net_merchant_settlement = round(gross_total - (gateway_fee + gateway_gst), 2)

            breakdown = {
                "order_id": order_id,
                "invoice_number": f"INV-{order_id.replace('order_', '').replace('ord_', '')[:10].upper()}",
                "seller_name": self.seller_name,
                "seller_gstin": self.seller_gstin,
                "seller_address": self.seller_address,
                "base_price_inr": taxable_base,
                "category": category,
                "hsn_code": hsn,
                "gst_rate_percent": int(round(rate * 100)),
                "is_inter_state": inter_state,
                "cgst_inr": cgst,
                "sgst_inr": sgst,
                "igst_inr": igst,
                "total_tax_inr": tax_amount,
                "gross_payable_inr": gross_total,
                "agentic_commerce_fee_inr": gateway_fee,
                "agentic_commerce_gst_inr": gateway_gst,
                "net_merchant_settlement_inr": net_merchant_settlement
            }
            log_debug_telemetry("gst_invoice_calculated", {"order_id": order_id, "gross": gross_total, "tax": tax_amount})
            return breakdown


tax_engine = GSTTaxEngine()
