"""
scripts/seed_cloud_catalog.py

High-performance bulk seeder for 10,240+ category-authentic SKUs in Supabase PostgreSQL.
Uses psycopg2.extras.execute_values for batch insertion (< 5s for 10k items) and
dense 384D pgvector embeddings for vector search.
Zero generic boilerplate descriptions.
"""

import os
import sys
import random
import json
import time
from typing import List, Dict, Any, Tuple
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from database.models import DATABASE_URL
from retrieval.embeddings import embedding_engine

# Category models with authentic domain engineering & trade specs
CATEGORY_SPECS = {
    "Electronics": {
        "hsn": "8471",
        "prefixes": ["Apex", "Titan", "Quantum", "Veloce", "Aero", "Pulse", "Helix", "Strata", "Nexus", "Matrix", "Krypton", "Spectra"],
        "items": [
            {
                "noun": "GeForce RTX 4090 Studio GPU 24GB",
                "price_range": (145000, 195000),
                "specs": [
                    "Ada Lovelace architecture with 16384 CUDA cores, 24GB GDDR6X 384-bit memory at 21 Gbps, 450W TGP, triple axial-tech vapor chamber cooling, and Dual BIOS.",
                    "Engineered for deep learning inference and 8K video pipelines with 4th Gen Tensor Cores, DLSS 3.5, and dual AV1 hardware encoders over PCIe 4.0 x16.",
                    "Full copper baseplate with liquid crystal polymer fan blades, zero-dB idle fan stop, 3x DisplayPort 1.4a and 2x HDMI 2.1a outputs."
                ]
            },
            {
                "noun": "PCIe 5.0 NVMe M.2 SSD 4TB",
                "price_range": (28000, 46000),
                "specs": [
                    "Phison E26 PCIe 5.0 x4 controller with 232-layer 3D TLC NAND, delivering 14,000 MB/s sequential reads and 12,500 MB/s sequential writes with 3000 TBW endurance.",
                    "Direct-contact nickel-plated copper heatsink with graphene heat-spreader, dynamic thermal throttling, and end-to-end hardware AES-256 encryption.",
                    "4GB LPDDR4 dedicated DRAM cache, Microsoft DirectStorage optimized, 2.4M random read IOPS for enterprise data science workloads."
                ]
            },
            {
                "noun": "27\" QHD 240Hz Pro OLED Reference Monitor",
                "price_range": (64990, 64990),
                "specs": [
                    "27-inch QHD (2560x1440) 240Hz RGB OLED panel, 0.03ms GtG response time, 99% DCI-P3, HDR10 with 1,000 nits peak brightness, HDMI 2.1, 3-Year Anti-Burn-In Warranty."
                ]
            },
            {
                "noun": "32\" 4K UHD 165Hz QD-OLED Creator Monitor",
                "price_range": (89490, 89490),
                "specs": [
                    "32-inch 4K UHD (3840x2160) 165Hz Quantum Dot OLED, 0.03ms GtG, 99.3% DCI-P3, 1,000,000:1 contrast ratio, 90W USB-C Power Delivery, hardware calibration LUT."
                ]
            },
            {
                "noun": "34\" Curved WQHD 240Hz OLED Ultrawide Monitor",
                "price_range": (108990, 108990),
                "specs": [
                    "34-inch 800R Curved WQHD (3440x1440) 240Hz OLED display, 21:9 cinematic aspect ratio, 0.03ms GtG, Thunderbolt 4 upstream KVM with 96W USB-PD, 2x HDMI 2.1."
                ]
            },
            {
                "noun": "49\" Dual-4K 240Hz Neo-OLED Curved Super Ultrawide Display",
                "price_range": (128800, 128800),
                "specs": [
                    "49-inch 32:9 Dual-4K (5120x1440) 240Hz Neo-OLED curved super ultrawide, DisplayPort 2.1 with UHBR20, dual HDMI 2.1, Dolby Vision, picture-by-picture dual input support."
                ]
            },
            {
                "noun": "Arm Cortex-A78 Industrial Edge Gateway",
                "price_range": (14500, 36000),
                "specs": [
                    "Octa-core Arm Cortex-A78 processing cluster clocked at 2.4 GHz with integrated 8 TOPS NPU for computer vision and industrial telemetry processing.",
                    "Dual isolated Gigabit Ethernet, CAN-FD, RS-485 interfaces, 16GB ECC LPDDR5, wide operating temperature range from -40C to 85C, and TPM 2.0 crypto-processor.",
                    "DIN-rail mountable aluminum finned enclosure, redundant 9-36V DC power inputs, and hardware watchdog timer for autonomous mission-critical operations."
                ]
            },
            {
                "noun": "Edge Low-Latency PCIe 5.0 Host Controller",
                "price_range": (34000, 58000),
                "specs": [
                    "PCIe Gen 5 x16 host interface controller with sub-microsecond packet latency, dual QSFP56 optical transceivers delivering up to 200 Gbps aggregate throughput.",
                    "Hardware RoCEv2 (RDMA over Converged Ethernet) offload engine, SR-IOV support with up to 1024 virtual functions, and on-die telemetry diagnostic telemetry.",
                    "Low-profile PCIe add-in card with passive aluminum thermal solution designed for dense 1U/2U high-performance rack servers."
                ]
            },
            {
                "noun": "Nearfield Studio Acoustic Reference Monitor",
                "price_range": (22000, 48000),
                "specs": [
                    "Bi-amplified 150W Class-D monitor featuring a 6.5-inch woven Kevlar woofer and 1-inch custom waveguide silk-dome tweeter with linear phase response from 38Hz to 24kHz.",
                    "Integrated 24-bit/96kHz DSP acoustic room tuning with FIR crossover filtering, boundary EQ compensation, and balanced XLR/TRS analog inputs.",
                    "MDF acoustic enclosure with optimized bass-reflex porting, magnetic shielding, and ultra-low harmonic distortion (THD < 0.2%)."
                ]
            }
        ]
    },
    "Power": {
        "hsn": "8504",
        "prefixes": ["Volt", "Ampere", "Surge", "Hyper", "Solaris", "ProCharge", "Omni", "Grid", "Dynamo", "CorePower", "ThunderVolt"],
        "items": [
            {
                "noun": "140W GaNFast Multi-Port USB-PD 3.1 Charger",
                "price_range": (3499, 6999),
                "specs": [
                    "Gallium Nitride (GaN III) power semiconductors delivering 140W single-port PD 3.1 output (28V/5A) capable of fast-charging a 16\" MacBook Pro to 50% in 28 minutes.",
                    "Smart dynamic power allocation across 3x USB-C and 1x USB-A ports, over-voltage/over-current/thermal active monitoring polling 3 million times per hour.",
                    "Compact aerospace-grade fireproof polycarbonate casing with foldable AC pins, 94.5% electrical conversion efficiency, and zero standby vampire draw."
                ]
            },
            {
                "noun": "25000mAh 145W Smart Laptop Power Bank",
                "price_range": (4499, 9299),
                "specs": [
                    "High-discharge auto-grade 21700 lithium-ion cells with 90Wh capacity, airline carry-on compliant, offering bi-directional 100W input and 145W total multi-port output.",
                    "Real-time TFT color display showing input/output wattage, estimated battery runtime, internal cell temperature, and overall battery cycle count.",
                    "Comprehensive 9-layer circuit protection including short-circuit, over-charge, over-discharge, and temperature threshold cutoffs."
                ]
            },
            {
                "noun": "Pure Sine Wave LiFePO4 Portable Power Station 1024Wh",
                "price_range": (38000, 68000),
                "specs": [
                    "1024Wh Lithium Iron Phosphate (LiFePO4) chemistry retaining 80%+ capacity after 3,500 full charge cycles, paired with a 1200W pure sine wave AC inverter (2400W surge).",
                    "Dual 230V AC outlets, 100W USB-PD ports, 12V/10A car socket, and 500W MPPT solar input supporting full recharge in under 2.5 hours.",
                    "Ultra-quiet cooling fans (<30dB under full load), EPS emergency power supply functionality with <20ms switchover time, and remote mobile app control."
                ]
            },
            {
                "noun": "Foldable Monocrystalline Solar Panel 200W IP67",
                "price_range": (12000, 24000),
                "specs": [
                    "High-efficiency A+ grade monocrystalline silicon cells with 23.4% solar conversion efficiency and durable ETFE surface lamination.",
                    "IP67 dust and waterproof rating with integrated adjustable kickstands, MC4 universal solar connectors, and built-in bypass diodes to prevent hot-spot shading loss.",
                    "Folds into a briefcase format with magnetic handles for rugged outdoor field work, expeditions, and off-grid emergency power generation."
                ]
            },
            {
                "noun": "Industrial Rackmount Surge Protector & Energy Monitor",
                "price_range": (42000, 78000),
                "specs": [
                    "1U 19-inch rackmount Power Distribution Unit with 8 IEC C13 outlets, 4,320 Joules MOV surge suppression, and sub-1-nanosecond response clamp time.",
                    "True RMS voltage, current, power factor, and cumulative kWh monitoring via front LCD and onboard SNMP/HTTP Ethernet management.",
                    "Individually switched outlets with remote reboot sequencing, circuit breaker protection, and dual ground status verification indicators."
                ]
            }
        ]
    },
    "Wearables": {
        "hsn": "9102",
        "prefixes": ["Aero", "Pulse", "Nova", "Titan", "Velo", "Horizon", "Orbit", "Aura", "Zenith", "Chronos", "Apex"],
        "items": [
            {
                "noun": "Titanium Biometric Multisport Smartwatch 47mm",
                "price_range": (18999, 42000),
                "specs": [
                    "Grade 5 aerospace titanium bezel with scratch-resistant sapphire crystal lens covering a 1.4-inch 1000-nit sunlight-visible AMOLED display.",
                    "Multi-band dual-frequency GNSS (GPS, GLONASS, Galileo, BeiDou) paired with advanced 8-LED photoplethysmography (PPG) optical sensor measuring heart rate and SpO2.",
                    "10 ATM water resistance (100 meters), onboard topographical offline mapping, titanium link bracelet with quick-release mechanism, and 18-day battery life."
                ]
            },
            {
                "noun": "Continuous Pulse SpO2 Sleep Tracker Health Band",
                "price_range": (4999, 11999),
                "specs": [
                    "Lightweight screenless fitness band engineered with medical-grade skin temperature sensors, electrodermal stress monitoring, and continuous optical pulse monitoring.",
                    "Breathable woven elastic textile strap, 5-day continuous battery runtime with magnetic wireless charging dock, and 50-meter water resistance rating.",
                    "Calculates daily recovery metrics, sleep stage architecture (Deep, REM, Light), cardiovascular strain, and respiratory variance."
                ]
            },
            {
                "noun": "Active Noise-Cancelling Spatial Audio Earbuds",
                "price_range": (7999, 21999),
                "specs": [
                    "Custom 11mm graphene composite dynamic drivers paired with balanced armature tweeters, supporting LDAC and LHDC 5.0 high-resolution audio codecs.",
                    "Hybrid adaptive active noise cancellation attenuating up to 48dB of ambient background noise with multi-mic bone-conduction voice pickup.",
                    "IP55 sweat and water resistance, spatial audio tracking with head orientation gyroscopes, and 38-hour total playback with Qi wireless charging case."
                ]
            },
            {
                "noun": "Augmented Reality Lightweight Glass HUD",
                "price_range": (38000, 68000),
                "specs": [
                    "Dual Micro-OLED binocular display engines projecting a crisp 1080p virtual display with 50-degree field of view and 1200 nits peak perceived brightness.",
                    "Geometric optical waveguides weighing only 72 grams, directional acoustic micro-speakers, touch-capacitive temple controls, and USB-C DisplayPort Alt Mode.",
                    "Designed for enterprise field diagnostics, heads-up navigation, and hands-free logistics order picking with ANSI Z87.1 impact-resistant lenses."
                ]
            },
            {
                "noun": "Electrodermal Bio-Ring Health & Recovery Monitor",
                "price_range": (9999, 22999),
                "specs": [
                    "Sleek non-allergenic titanium outer shell with PVD coating and medical-grade biocompatible resin interior housing infrared PPG sensors and skin temperature sensors.",
                    "Measures resting heart rate, HRV trends, sleep efficiency, and circadian rhythm alignment with zero screen distractions and 7-day battery life.",
                    "Water-resistant up to 100 meters, ultra-lightweight 4-gram construction, and calibrated inductive sizing kit compatibility."
                ]
            }
        ]
    },
    "Apparel": {
        "hsn": "6109",
        "prefixes": ["Heritage", "Raw", "Atelier", "Artisan", "TechKnit", "Tailored", "Storm", "Vanguard", "Field", "Selvedge", "Wrogn"],
        "items": [
            {
                "noun": "Selvedge Denim Slim Tapered Jeans 14.5oz",
                "price_range": (3499, 7999),
                "specs": [
                    "Woven in Kurashiki, Okayama on vintage Toyoda shuttle looms using 100% long-staple Zimbabwean cotton rope-dyed in authentic pure indigo.",
                    "14.5oz unsanforized right-hand twill featuring a classic redline selvedge ID, solid brass custom donut buttons, and hidden back pocket copper rivets.",
                    "Heavyweight vegetable-tanned leather waistband patch, lined rear pockets, and chain-stitched hems designed to fade with high-contrast honeycombs and whiskers."
                ]
            },
            {
                "noun": "Combed Supima Cotton Oxford Button-Down Shirt",
                "price_range": (1899, 4499),
                "specs": [
                    "Woven from 100% American-grown Supima extra-long staple cotton in a substantial 160 GSM two-ply royal Oxford basketweave.",
                    "Natural mother-of-pearl buttons cross-stitched for permanence, soft unlined collar with perfect roll, split back yoke, and clean single-needle tailoring.",
                    "Pre-washed for a soft broken-in hand feel, breathable year-round comfort, and durable resistance to pilling and color fading."
                ]
            },
            {
                "noun": "All-Weather 3-Layer GORE-TEX Storm Parka",
                "price_range": (8999, 21999),
                "specs": [
                    "70D recycled nylon face fabric bonded to a waterproof/breathable ePTFE membrane with GORE-TEX C-KNIT backer technology (28,000mm hydrostatic head).",
                    "Fully taped 13mm micro-seams, water-resistant YKK AquaGuard two-way front zipper, dual underarm pit zips for ventilation, and cohort hood adjustment.",
                    "Internal bonded storm flap, zippered security pockets, articulated sleeves for unrestricted movement, and lightweight packable design."
                ]
            },
            {
                "noun": "Merino Wool 250GSM Thermal Quarter-Zip Pullover",
                "price_range": (2999, 6499),
                "specs": [
                    "Crafted from 100% superfine 18.5-micron Australian merino wool with an interlocking knit structure providing exceptional warmth-to-weight ratio.",
                    "Naturally odor-resistant, moisture-wicking, and temperature-regulating with flatlock anti-chafing seams and offset shoulder panels.",
                    "YKK reverse coil quarter-zip with chin guard, dropped tail hem for coverage, and machine-washable total easy care treatment."
                ]
            },
            {
                "noun": "Ripstop Cordura Tactical Field Cargo Pants",
                "price_range": (2499, 5499),
                "specs": [
                    "Constructed from 220 GSM Cordura 500D stretch ripstop nylon blend (65% cotton, 33% nylon, 2% spandex) with durable water repellent (DWR) coating.",
                    "Articulated knees with internal knee pad pockets, gusseted crotch for mobility, reinforced hand pocket knife clips, and 8-pocket ergonomic layout.",
                    "Bar-tacked stress points, heavy-duty YKK brass zipper fly, and adjustable hook-and-loop ankle cuffs for all-terrain versatility."
                ]
            }
        ]
    },
    "Dairy": {
        "hsn": "0401",
        "prefixes": ["Vedic", "Pristine", "Gir Veda", "Artisanal", "Heritage", "Meadow", "Highland", "PureRoots", "Satvik", "Organic"],
        "items": [
            {
                "noun": "A2 Gir Cow Traditional Bilona Curd Ghee 500ml",
                "price_range": (1250, 1950),
                "specs": [
                    "Prepared exclusively from milk of grass-fed indigenous Gir cows using the age-old Vedic Bilona method: hand-churned cultured curd simmered on slow cow-dung fire.",
                    "Rich in fat-soluble vitamins A, D, E, and K, loaded with Omega-3 and Omega-9 fatty acids, zero trans fats, and distinct golden granular texture.",
                    "Lab-tested 100% free from A1 beta-casein, hormones, antibiotics, or synthetic additives, packaged in pharmaceutical-grade UV-protective amber glass."
                ]
            },
            {
                "noun": "Cold-Pasteurized Farm-Fresh A2 Whole Milk 1L",
                "price_range": (85, 140),
                "specs": [
                    "Raw single-origin whole milk sourced from certified pastured Gir and Sahiwal cows, gently low-temperature long-time (LTLT) pasteurized to retain enzymes.",
                    "Contains 4.5% natural milk fat, 8.8% solids-not-fat (SNF), naturally sweet taste, and superior digestibility due to authentic A2 beta-casein protein.",
                    "Chilled to 4 degrees Celsius within 45 minutes of milking, bottled in recyclable sanitized glass bottles with tamper-evident seal."
                ]
            },
            {
                "noun": "Cave-Aged Clothbound Raw Milk Cheddar 250g",
                "price_range": (480, 890),
                "specs": [
                    "Handcrafted raw cow's milk cheddar aged for 18 months in controlled limestone caves with natural lard clothbinding allowing steady moisture evaporation.",
                    "Complex savory flavor profile featuring caramelized butterscotch, earthy mineral notes, and crystalline crunchy tyrosine clusters.",
                    "Made with traditional animal-free vegetable rennet and pure sea salt, vacuum-sealed to preserve natural crumbly yet creamy consistency."
                ]
            },
            {
                "noun": "Cultured European Salted Table Butter 500g",
                "price_range": (360, 620),
                "specs": [
                    "Churned from sweet cream cultured with active lactic ferments over 24 hours, yielding an authentic 83% butterfat content and deep hazelnut aroma.",
                    "Lightly seasoned with fleur de sel sea salt crystals, offering a dense velvety mouthfeel and superior lamination for pastry baking and cooking.",
                    "Wrapped in moisture-resistant gold parchment foil, free from artificial colorants, stabilizers, or added preservatives."
                ]
            },
            {
                "noun": "Greek Strained Probiotic High-Protein Yogurt 400g",
                "price_range": (140, 280),
                "specs": [
                    "Authentically triple-strained through fine cheesecloth to remove excess whey, resulting in a thick decadent texture with 10g protein per 100g serving.",
                    "Contains 6 live and active probiotic strains including Lactobacillus acidophilus and Bifidobacterium lactis to support optimal gut microbiome health.",
                    "Zero added sugar, zero thickeners, gelatin, or modified starches, packed in BPA-free recyclable tubs."
                ]
            }
        ]
    },
    "Bakery": {
        "hsn": "1905",
        "prefixes": ["Hearth", "Stone-Milled", "Levain", "Golden Crust", "Boulangerie", "Rustic", "Pain d'Or", "WildCrust", "Artisan"],
        "items": [
            {
                "noun": "Wild-Fermented San Francisco Sourdough Boule 750g",
                "price_range": (195, 380),
                "specs": [
                    "Naturally leavened with a 100-year-old sourdough starter over a 36-hour cold fermentation process, utilizing stone-ground unbleached heritage wheat.",
                    "Baked on lava stone decks to produce an ear-split blistered dark mahogany crust with a moist open-alveoli honeycomb crumb and balanced tangy acidity.",
                    "Contains only four ingredients: heritage flour, filtered water, starter, and unrefined Atlantic sea salt. Zero commercial baker's yeast."
                ]
            },
            {
                "noun": "French Normandy Butter Flaky Croissant 4-Pack",
                "price_range": (260, 520),
                "specs": [
                    "Classic 27-layer laminated viennoiserie pastry folded with authentic Normandy AOP churned butter (84% butterfat) and cold-fermented French T55 flour.",
                    "Golden crisp gossamer exterior yielding into an airy honeycomb interior with rich buttery sweetness and subtle fermented vanilla aroma.",
                    "Baked fresh daily in deck ovens, packaged in ventilated kraft paper bakery boxes to maintain optimal crust crispness."
                ]
            },
            {
                "noun": "Ancient Grain Sprouted Spelt Hearth Loaf 600g",
                "price_range": (180, 340),
                "specs": [
                    "Slow-fermented artisan loaf prepared with 100% organic whole sprouted spelt, toasted flaxseed, sunflower seeds, and cracked whole rye berries.",
                    "High in dietary fiber, bioavailable magnesium, and naturally low in gluten index, offering an earthy nutty crumb with exceptional keeping quality.",
                    "Dense chewy slice texture ideal for savory tartines, artisan sandwiches, and gourmet cheese boards."
                ]
            },
            {
                "noun": "Valrhona 70% Dark Chocolate Sea Salt Brioche Babka",
                "price_range": (380, 720),
                "specs": [
                    "Enriched buttery brioche dough braided with decadent Valrhona Guanaja 70% dark chocolate ganache and roasted hazelnut praline ribbons.",
                    "Brushed with Madagascar bourbon vanilla bean syrup and topped with flaky Maldon sea salt crystals for a balanced bittersweet crunch.",
                    "Baked in small artisanal batches in Nordic cedar loaf pans for uniform crumb structure and lasting moisture."
                ]
            },
            {
                "noun": "Rustic Rosemary Sea Salt Olive Oil Focaccia 500g",
                "price_range": (160, 310),
                "specs": [
                    "High-hydration (85%) Ligurian-style focaccia dimpled by hand and steeped in cold-pressed extra virgin olive oil from Greek Koroneiki olives.",
                    "Topped with fresh garden rosemary sprigs, slow-roasted garlic cloves, and crunchy Sicilian coarse sea salt crystals.",
                    "Crisp bottom crust with pillow-soft cloud-like interior, perfect for dipping in aged balsamic vinegar or pairing with charcuterie."
                ]
            }
        ]
    }
}


def generate_product_tuples(count: int = 10240) -> List[Tuple]:
    """Generates 10,240+ category-authentic product tuples."""
    tuples = []
    categories = list(CATEGORY_SPECS.keys())
    
    for i in range(count):
        cat = categories[i % len(categories)]
        cat_data = CATEGORY_SPECS[cat]
        prefix = random.choice(cat_data["prefixes"])
        item = random.choice(cat_data["items"])
        
        pid = f"prod_{cat[:3].lower()}_{1000 + i}"
        sku = f"SKU-{cat[:3].upper()}-{1000 + i:05d}"
        
        title = f"{prefix} {item['noun']}"
        min_p, max_p = item["price_range"]
        price_inr = round(random.uniform(min_p, max_p), 2)
        stock_qty = random.randint(5, 120)
        
        spec_text = random.choice(item["specs"])
        desc = f"{title}. {spec_text} Category: {cat} (HSN {cat_data['hsn']})."
        
        meta = json.dumps({
            "hsn": cat_data["hsn"],
            "category": cat,
            "rating": round(random.uniform(4.2, 5.0), 1),
            "in_stock": True,
            "stock_quantity": stock_qty
        })
        
        tuples.append((
            pid,
            sku,
            title,
            cat,
            price_inr,
            stock_qty,
            desc,
            True,
            meta
        ))
    return tuples


def run_bulk_seed(count: int = 10240, embed_count: int = 100):
    start_time = time.time()
    db_url = os.environ.get("DATABASE_URL", "")
    
    # Ensure sync psycopg2 URL
    sync_url = db_url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    
    print(f"Generating {count} category-authentic SKU records...", flush=True)
    product_tuples = generate_product_tuples(count)
    print(f"Generated {len(product_tuples)} items with authentic specs. Connecting to PostgreSQL...", flush=True)
    
    import psycopg2
    import psycopg2.extras
    
    conn = psycopg2.connect(sync_url)
    conn.autocommit = False
    cursor = conn.cursor()
    
    try:
        upsert_sql = """
        INSERT INTO public.products (
            id, sku, title, category, price_inr, stock_quantity, description, in_stock, metadata, created_at, updated_at
        ) VALUES %s
        ON CONFLICT (id) DO UPDATE SET
            sku = EXCLUDED.sku,
            title = EXCLUDED.title,
            category = EXCLUDED.category,
            price_inr = EXCLUDED.price_inr,
            stock_quantity = EXCLUDED.stock_quantity,
            description = EXCLUDED.description,
            in_stock = EXCLUDED.in_stock,
            metadata = EXCLUDED.metadata,
            updated_at = NOW();
        """
        
        # Batch upsert in chunks of 1000
        batch_size = 1000
        print(f"Executing batch upserts (chunk size: {batch_size})...", flush=True)
        for i in range(0, len(product_tuples), batch_size):
            chunk = product_tuples[i:i + batch_size]
            psycopg2.extras.execute_values(
                cursor,
                upsert_sql,
                chunk,
                template="(%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW(), NOW())",
                page_size=batch_size
            )
            conn.commit()
            print(f"  Upserted {min(i + batch_size, len(product_tuples))}/{len(product_tuples)} products (elapsed: {time.time()-start_time:.1f}s)", flush=True)

        # Seed knowledge base embeddings for the top items
        print(f"Seeding dense vector embeddings for top {embed_count} products...", flush=True)
        top_items = product_tuples[:embed_count]
        docs = [f"{t[2]}. {t[6]}" for t in top_items]
        embeddings = embedding_engine.encode(docs)
        
        kb_rows = []
        for it, doc, emb in zip(top_items, docs, embeddings):
            emb_list = emb.tolist() if hasattr(emb, "tolist") else [float(x) for x in emb]
            emb_str = f"[{','.join(str(float(x)) for x in emb_list)}]"
            meta_str = json.dumps({"product_id": it[0], "category": it[3], "price_inr": it[4]})
            kb_rows.append((f"kb_{it[0]}", doc, meta_str, emb_str))
            
        kb_sql = """
        INSERT INTO public.knowledge_embeddings (id, content, metadata, embedding, updated_at)
        VALUES %s
        ON CONFLICT (id) DO UPDATE SET
            content = EXCLUDED.content,
            metadata = EXCLUDED.metadata,
            embedding = EXCLUDED.embedding,
            updated_at = NOW();
        """
        psycopg2.extras.execute_values(
            cursor,
            kb_sql,
            kb_rows,
            template="(%s, %s, %s::jsonb, %s::vector, NOW())",
            page_size=200
        )
        conn.commit()
        print(f"  Upserted {len(kb_rows)} knowledge embeddings.", flush=True)

        # Seed policies
        from retrieval.policy_store import DEFAULT_MERCHANT_POLICIES
        print(f"Seeding {len(DEFAULT_MERCHANT_POLICIES)} merchant policies...", flush=True)
        pol_texts = [f"{p['title']}. {p['conditions']}. Rule: {p.get('rule_summary', '')}" for p in DEFAULT_MERCHANT_POLICIES]
        pol_embs = embedding_engine.encode(pol_texts)
        
        pol_rows = []
        for p, txt, emb in zip(DEFAULT_MERCHANT_POLICIES, pol_texts, pol_embs):
            emb_list = emb.tolist() if hasattr(emb, "tolist") else [float(x) for x in emb]
            emb_str = f"[{','.join(str(float(x)) for x in emb_list)}]"
            pol_rows.append((p["id"], p["id"], p.get("title", ""), txt, json.dumps(p), emb_str))
            
        pol_sql = """
        INSERT INTO public.policy_embeddings (id, policy_id, title, rule_text, metadata, embedding, created_at)
        VALUES %s
        ON CONFLICT (id) DO UPDATE SET
            policy_id = EXCLUDED.policy_id,
            title = EXCLUDED.title,
            rule_text = EXCLUDED.rule_text,
            metadata = EXCLUDED.metadata,
            embedding = EXCLUDED.embedding,
            created_at = NOW();
        """
        psycopg2.extras.execute_values(
            cursor,
            pol_sql,
            pol_rows,
            template="(%s, %s, %s, %s, %s::jsonb, %s::vector, NOW())",
            page_size=50
        )
        conn.commit()
        print(f"  Upserted {len(pol_rows)} policy vectors.", flush=True)

        # Final Verification Queries
        cursor.execute("SELECT count(*) FROM public.products;")
        total_prods = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM public.products WHERE description LIKE '%manufactured to strict enterprise specifications%';")
        bp_count = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM public.products WHERE in_stock = true AND stock_quantity > 0;")
        in_stock_count = cursor.fetchone()[0]
        
        print("\n--- FINAL SEEDING VERIFICATION ---", flush=True)
        print(f"Total Products in Supabase: {total_prods}", flush=True)
        print(f"In-Stock Products with Positive Quantity: {in_stock_count}", flush=True)
        print(f"Boilerplate Spec Rows Remaining: {bp_count} (must be 0)", flush=True)
        print(f"Total Seeding Time: {time.time()-start_time:.2f}s", flush=True)
        
        # Populate Redis cache key if redis is accessible
        try:
            from core.redis_client import get_sync_redis_client
            r = get_sync_redis_client()
            if r:
                r.setex("catalog:in_stock_count", 300, str(in_stock_count))
                print(f"Cached in-stock count ({in_stock_count}) in Redis.", flush=True)
        except Exception as r_err:
            print(f"Redis cache notice: {r_err}", flush=True)

    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 10240
    run_bulk_seed(count=count, embed_count=100)
