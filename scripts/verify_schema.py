import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
db_url = os.environ.get("DATABASE_URL")
if not db_url:
    raise RuntimeError("DATABASE_URL environment variable is not set")

if "postgresql+asyncpg://" in db_url:
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
elif "postgres://" in db_url:
    db_url = db_url.replace("postgres://", "postgresql+psycopg2://")
elif "postgresql+psycopg://" in db_url:
    db_url = db_url.replace("postgresql+psycopg://", "postgresql+psycopg2://")
elif db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg2://")

engine = create_engine(db_url, connect_args={"connect_timeout": 15})
with engine.connect() as conn:
    cols = conn.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_name='products' AND column_name IN ('stock_quantity', 'search_vector')")).fetchall()
    print("VERIFIED COLUMNS:", cols)
    idxs = conn.execute(text("SELECT indexname FROM pg_indexes WHERE tablename='products' AND indexname IN ('idx_products_search_gin', 'idx_products_title_trgm')")).fetchall()
    print("VERIFIED INDEXES:", idxs)

    total = conn.execute(text("SELECT count(1) FROM public.products")).scalar()
    print("TOTAL PRODUCTS IN SUPABASE:", total)
    bp = conn.execute(text("SELECT count(1) FROM public.products WHERE description LIKE '%manufactured to strict enterprise specifications%'")).scalar()
    print("BOILERPLATE ROWS REMAINING:", bp)
    in_stock = conn.execute(text("SELECT count(1) FROM public.products WHERE in_stock = true AND stock_quantity > 0")).scalar()
    print("IN-STOCK WITH STOCK QUANTITY > 0:", in_stock)
