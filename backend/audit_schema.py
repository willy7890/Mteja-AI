import asyncio
import os
from dotenv import load_dotenv
load_dotenv('.env')
import asyncpg
from app.core.database import Base


async def main():
    url = os.getenv("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncio.wait_for(asyncpg.connect(url), timeout=20)
    db_tables = {}
    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"
    )
    for t in rows:
        tname = t["table_name"]
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=$1", tname
        )
        db_tables[tname] = {c["column_name"] for c in cols}

    issues = []
    for mapper in Base.registry.mappers:
        cls = mapper.mapped_class
        tname = cls.__tablename__
        model_cols = {c.key for c in cls.__table__.columns}
        if tname not in db_tables:
            issues.append(f"MISSING TABLE {tname} (model {cls.__name__})")
            continue
        for col in model_cols:
            if col not in db_tables[tname]:
                issues.append(f"MISSING COLUMN {tname}.{col} (model {cls.__name__})")

    if issues:
        print("ISSUES FOUND:")
        for i in issues:
            print(" ", i)
    else:
        print("ALL MODEL COLUMNS PRESENT IN DATABASE")

    await conn.close()


asyncio.run(asyncio.wait_for(main(), timeout=50))
