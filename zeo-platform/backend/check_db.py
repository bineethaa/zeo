import asyncio
from db import db

async def main():
    print(await db.clinics.count_documents({}))
    docs = await db.clinics.find().to_list(10)
    for doc in docs:
        print(doc.get("slug"))

asyncio.run(main())
