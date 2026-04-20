"""
scripts/seed_inbuilt_hazards.py

One-time migration script — reads inbuilt_hazards.json from disk
and inserts all hazards into the fmea_db.inbuilt_hazards MongoDB collection.

Safe to run multiple times — skips any hazard_id that already exists.

Usage:
    python scripts/seed_inbuilt_hazards.py

Requirements:
    - .env file with MONGODB_URL and DATABASE_NAME set
    - inbuilt_hazards.json accessible from the project root
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from motor.motor_asyncio import AsyncIOMotorClient

# =============================================================================
# CONFIGURATION
# =============================================================================

MONGODB_URL   = os.getenv("MONGODB_URL", os.getenv("MONGOURL", "mongodb://localhost:27017"))
DATABASE_NAME = os.getenv("DATABASE_NAME", "fmea_db")
COLLECTION    = "inbuilt_hazards"

# =============================================================================
# FIND JSON FILE
# =============================================================================

def find_json_file() -> Path:
    """Walk up the directory tree to find inbuilt_hazards.json."""
    current = Path(__file__).resolve().parent
    for _ in range(10):
        candidate = current / "data" / "inbuilt_hazards.json"
        if candidate.exists():
            return candidate
        candidate = current / "inbuilt_hazards.json"
        if candidate.exists():
            return candidate
        current = current.parent
    raise FileNotFoundError(
        "inbuilt_hazards.json not found. "
        "Make sure it exists at app/api/v1/data/inbuilt_hazards.json"
    )

# =============================================================================
# MIGRATION
# =============================================================================

async def seed():
    # ── Load JSON ─────────────────────────────────────────────────────────────
    try:
        json_path = find_json_file()
        print(f"📄 Found JSON at: {json_path}")
    except FileNotFoundError as e:
        print(f"❌ {e}")
        sys.exit(1)

    with open(json_path) as f:
        hazards = json.load(f)

    print(f"   {len(hazards)} hazards in JSON file")

    # ── Connect to MongoDB ────────────────────────────────────────────────────
    client = AsyncIOMotorClient(MONGODB_URL)
    db     = client[DATABASE_NAME]
    col    = db[COLLECTION]

    print(f"\n🔌 Connected to MongoDB")
    print(f"   Database:   {DATABASE_NAME}")
    print(f"   Collection: {COLLECTION}")

    # ── Check existing ────────────────────────────────────────────────────────
    existing_docs = await col.find({}, {"hazard_id": 1}).to_list(length=None)
    existing_ids  = {d["hazard_id"] for d in existing_docs}
    print(f"\n📊 Existing documents in collection: {len(existing_ids)}")

    # ── Insert new hazards ────────────────────────────────────────────────────
    now      = datetime.utcnow()
    inserted = 0
    skipped  = 0

    for hazard in hazards:
        hazard_id = hazard.get("hazard_id", "").strip()

        if not hazard_id:
            print(f"  ⚠️  Skipping entry with no hazard_id: {hazard}")
            skipped += 1
            continue

        if hazard_id in existing_ids:
            print(f"  ⏭️  Skipping {hazard_id} — already exists")
            skipped += 1
            continue

        doc = {
            "hazard_id":   hazard_id,
            "name":        hazard.get("name", "").strip(),
            "description": hazard.get("description", "").strip(),
            "created_at":  now,
            "updated_at":  now,
        }

        await col.insert_one(doc)
        print(f"  ✅ Inserted {hazard_id}: {doc['name']}")
        inserted += 1

    # ── Create index on hazard_id ─────────────────────────────────────────────
    await col.create_index("hazard_id", unique=True)
    print(f"\n📌 Unique index on hazard_id ensured")

    # ── Summary ───────────────────────────────────────────────────────────────
    total = await col.count_documents({})
    print(f"\n{'='*50}")
    print(f"✅ Migration complete")
    print(f"   Inserted: {inserted}")
    print(f"   Skipped:  {skipped}")
    print(f"   Total in collection: {total}")
    print(f"{'='*50}")

    client.close()


if __name__ == "__main__":
    asyncio.run(seed())