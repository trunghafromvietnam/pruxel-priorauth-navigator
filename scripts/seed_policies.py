# scripts/seed_policies.py
import json, os
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv()
db = MongoClient(os.environ["MONGODB_URI"])[os.environ.get("MONGODB_DB", "priorauth")]

with open("data/policies.json", encoding="utf-8") as f:
    for p in json.load(f):
        p["_id"] = p.pop("policy_id")        # dùng policy_id làm _id
        db.policies.replace_one({"_id": p["_id"]}, p, upsert=True)

print("Seeded", db.policies.count_documents({}), "policies")