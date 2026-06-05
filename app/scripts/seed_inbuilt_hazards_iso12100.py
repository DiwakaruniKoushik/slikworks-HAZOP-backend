"""
scripts/seed_inbuilt_hazards_iso12100.py

Loads the ISO 12100 (machinery-safety) inbuilt hazards from
app/data/inbuilt_hazards_iso12100.json into the SAME `inbuilt_hazards`
MongoDB collection, tagged with `standard: "iso12100"`.

The existing 55 ISO 26262 hazards are left untouched — the GET endpoint
treats docs with no `standard` field as iso26262, so no migration is needed.

Idempotent — skips any hazard_id that already exists.

Usage:
    python app/scripts/seed_inbuilt_hazards_iso12100.py

Requirements:
    - .env with MONGODB_URL and DATABASE_NAME set (DATABASE_NAME=fmea_db_preview for preview)
    - app/data/inbuilt_hazards_iso12100.json present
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

MONGODB_URL   = os.getenv("MONGODB_URL", os.getenv("MONGOURL", "mongodb://localhost:27017"))
DATABASE_NAME = os.getenv("DATABASE_NAME", "fmea_db")
COLLECTION    = "inbuilt_hazards"
STANDARD      = "iso12100"


def find_json_file() -> Path:
    """Walk up the tree to find data/inbuilt_hazards_iso12100.json."""
    current = Path(__file__).resolve().parent
    for _ in range(10):
        candidate = current / "data" / "inbuilt_hazards_iso12100.json"
        if candidate.exists():
            return candidate
        candidate = current / "inbuilt_hazards_iso12100.json"
        if candidate.exists():
            return candidate
        current = current.parent
    raise FileNotFoundError(
        "inbuilt_hazards_iso12100.json not found (expected at app/data/)."
    )


async def seed():
    try:
        json_path = find_json_file()
        print(f"📄 Found JSON at: {json_path}")
    except FileNotFoundError as e:
        print(f"❌ {e}")
        sys.exit(1)

    with open(json_path, encoding="utf-8") as f:
        hazards = json.load(f)
    print(f"   {len(hazards)} ISO 12100 hazards in JSON file")

    client = AsyncIOMotorClient(MONGODB_URL)
    db     = client[DATABASE_NAME]
    col    = db[COLLECTION]

    print(f"\n🔌 Connected — db={DATABASE_NAME} collection={COLLECTION}")

    existing_docs = await col.find({}, {"hazard_id": 1}).to_list(length=None)
    existing_ids  = {d["hazard_id"] for d in existing_docs}
    print(f"📊 Existing documents in collection: {len(existing_ids)}")

    now      = datetime.utcnow()
    inserted = 0
    skipped  = 0

    for hazard in hazards:
        hazard_id = (hazard.get("hazard_id") or "").strip()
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
            "name":        (hazard.get("name") or "").strip(),
            "description": (hazard.get("description") or "").strip(),
            "category":    (hazard.get("category") or "").strip(),
            "standard":    STANDARD,
            "created_at":  now,
            "updated_at":  now,
        }
        await col.insert_one(doc)
        print(f"  ✅ Inserted {hazard_id}: {doc['name']}")
        inserted += 1

    await col.create_index("hazard_id", unique=True)

    total    = await col.count_documents({})
    iso12100 = await col.count_documents({"standard": "iso12100"})
    print(f"\n{'='*50}")
    print(f"✅ ISO 12100 seed complete")
    print(f"   Inserted: {inserted}   Skipped: {skipped}")
    print(f"   Total in collection: {total}   (iso12100: {iso12100})")
    print(f"{'='*50}")

    client.close()


if __name__ == "__main__":
    asyncio.run(seed())
