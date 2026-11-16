import os
import sys
import asyncio
import re

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from database.models import AsyncSessionLocal
from sqlalchemy import text

TIER_SPECS = {
    "Strata": {
        "title": 'Strata 28" 4K 60Hz Precision Designer Display',
        "price_inr": 49990.00,
        "description": 'Strata 28" 4K 60Hz Precision Designer Display. 28-inch 4K UHD (3840x2160) 60Hz IPS panel, 99% sRGB color accuracy, 350 nits brightness, HDMI 2.0 and DisplayPort 1.2, ergonomic tilt-adjustable stand. Category: Electronics (HSN 8471).',
    },
    "Pulse": {
        "title": 'Pulse 27" QHD 165Hz Fast-IPS Esports Gaming Display',
        "price_inr": 34990.00,
        "description": 'Pulse 27" QHD 165Hz Fast-IPS Esports Gaming Display. 27-inch QHD (2560x1440) 165Hz Fast-IPS gaming display, 1ms GtG response time, AMD FreeSync Premium, 95% DCI-P3, DisplayPort 1.4 and dual HDMI 2.0. Category: Electronics (HSN 8471).',
    },
    "Aero": {
        "title": 'Aero 27" QHD 240Hz Pro OLED Reference Monitor',
        "price_inr": 64990.00,
        "description": 'Aero 27" QHD 240Hz Pro OLED Reference Monitor. 27-inch QHD (2560x1440) 240Hz RGB OLED panel, 0.03ms GtG response time, 99% DCI-P3, HDR10 with 1,000 nits peak brightness, HDMI 2.1, 3-Year Anti-Burn-In Warranty. Category: Electronics (HSN 8471).',
    },
    "Krypton": {
        "title": 'Krypton 27" 4K 144Hz QD-MiniLED Gaming & Studio Display',
        "price_inr": 74900.00,
        "description": 'Krypton 27" 4K 144Hz QD-MiniLED Gaming & Studio Display. 27-inch 4K UHD (3840x2160) 144Hz Quantum Dot Mini-LED with 1,152 local dimming zones, VESA DisplayHDR 1000, 98% Adobe RGB, HDMI 2.1 and 65W USB-C PD. Category: Electronics (HSN 8471).',
    },
    "Veloce": {
        "title": 'Veloce 27" QHD 360Hz Esports OLED Tournament Display',
        "price_inr": 79900.00,
        "description": 'Veloce 27" QHD 360Hz Esports OLED Tournament Display. 27-inch QHD (2560x1440) 360Hz Gen-3 QD-OLED esports display, 0.03ms GtG, custom heatsink with graphene thermal film, dual DisplayPort 1.4 DSC and HDMI 2.1. Category: Electronics (HSN 8471).',
    },
    "Matrix": {
        "title": 'Matrix 32" 4K UHD 165Hz QD-OLED Creator Monitor',
        "price_inr": 89490.00,
        "description": 'Matrix 32" 4K UHD 165Hz QD-OLED Creator Monitor. 32-inch 4K UHD (3840x2160) 165Hz Quantum Dot OLED, 0.03ms GtG, 99.3% DCI-P3, 1,000,000:1 contrast ratio, 90W USB-C Power Delivery, hardware calibration LUT. Category: Electronics (HSN 8471).',
    },
    "Spectra": {
        "title": 'Spectra 32" 4K 144Hz ProArt OLED Reference Monitor',
        "price_inr": 94990.00,
        "description": 'Spectra 32" 4K 144Hz ProArt OLED Reference Monitor. 32-inch 4K UHD (3840x2160) 144Hz True 10-bit RGB OLED reference panel, Delta E < 1.0 factory color calibration report, 100% Rec.709, built-in motorized colorimeter. Category: Electronics (HSN 8471).',
    },
    "Nexus": {
        "title": 'Nexus 32" 4K 160Hz Mini-LED Professional Color Reference Display',
        "price_inr": 102500.00,
        "description": 'Nexus 32" 4K 160Hz Mini-LED Professional Color Reference Display. 32-inch 4K UHD (3840x2160) 160Hz IPS panel with 2,304 Mini-LED zones, VESA DisplayHDR 1400, 99% Adobe RGB & DCI-P3, 100W USB-C PD, integrated KVM. Category: Electronics (HSN 8471).',
    },
    "Titan": {
        "title": 'Titan 34" Curved WQHD 240Hz OLED Ultrawide Monitor',
        "price_inr": 108990.00,
        "description": 'Titan 34" Curved WQHD 240Hz OLED Ultrawide Monitor. 34-inch 800R Curved WQHD (3440x1440) 240Hz OLED display, 21:9 cinematic aspect ratio, 0.03ms GtG, Thunderbolt 4 upstream KVM with 96W USB-PD, 2x HDMI 2.1. Category: Electronics (HSN 8471).',
    },
    "Helix": {
        "title": 'Helix 38" UltraWide Curved WQHD+ 144Hz Studio Reference Monitor',
        "price_inr": 118500.00,
        "description": 'Helix 38" UltraWide Curved WQHD+ 144Hz Studio Reference Monitor. 38-inch 2300R Curved WQHD+ (3840x1600) 144Hz Nano-IPS panel, 98% DCI-P3, Thunderbolt 4 daisy-chaining, integrated 4-port USB 3.2 hub, internal 15W stereo speakers. Category: Electronics (HSN 8471).',
    },
    "Quantum": {
        "title": 'Quantum 49" Dual-4K 240Hz Neo-OLED Curved Super Ultrawide Display',
        "price_inr": 128800.00,
        "description": 'Quantum 49" Dual-4K 240Hz Neo-OLED Curved Super Ultrawide Display. 49-inch 32:9 Dual-4K (5120x1440) 240Hz Neo-OLED curved super ultrawide, DisplayPort 2.1 with UHBR20, dual HDMI 2.1, Dolby Vision, picture-by-picture dual input support. Category: Electronics (HSN 8471).',
    },
    "Apex": {
        "title": 'Apex 42" 4K 138Hz OLED Studio & Broadcast Master Monitor',
        "price_inr": 134900.00,
        "description": 'Apex 42" 4K 138Hz OLED Studio & Broadcast Master Monitor. 42-inch 4K UHD (3840x2160) 138Hz OLED broadcast panel, 12G-SDI and HDMI 2.1 inputs, 3D LUT import via USB, waveform and vectorscope monitoring overlays. Category: Electronics (HSN 8471).',
    },
    "Zenith": {
        "title": 'Zenith 32" 6K Retina HDR Studio Reference Monitor with Nano-Texture Glass',
        "price_inr": 144900.00,
        "description": 'Zenith 32" 6K Retina HDR Studio Reference Monitor with Nano-Texture Glass. 32-inch 6K (6016x3384) Retina IPS reference monitor with 218 PPI, 1,600 nits sustained peak HDR brightness, Nano-Texture anti-glare glass etching, dual Thunderbolt 4 ports. Category: Electronics (HSN 8471).',
    },
}

async def migrate_monitors():
    async with AsyncSessionLocal() as db:
        res = await db.execute(text("SELECT id, title FROM public.products WHERE title ILIKE '%4K OLED Precision Reference Monitor%'"))
        rows = res.fetchall()
        print(f"Found {len(rows)} monitor records to update with tier-differentiated specs...")

        updated_count = 0
        for pid, title in rows:
            brand = title.split()[0] if title else ""
            if brand in TIER_SPECS:
                spec = TIER_SPECS[brand]
                new_title = spec["title"]
                new_price = spec["price_inr"]
                new_desc = spec["description"]
                await db.execute(
                    text("""
                        UPDATE public.products
                        SET title = CAST(:title AS VARCHAR),
                            price_inr = CAST(:price AS NUMERIC),
                            description = CAST(:desc AS TEXT)
                        WHERE id = CAST(:pid AS VARCHAR)
                    """),
                    {
                        "title": str(new_title),
                        "price": float(new_price),
                        "desc": str(new_desc),
                        "pid": str(pid),
                    }
                )
                updated_count += 1

        await db.commit()
        print(f"Successfully migrated {updated_count} monitors to distinct hardware tiers.")

if __name__ == "__main__":
    asyncio.run(migrate_monitors())
