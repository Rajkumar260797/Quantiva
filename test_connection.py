
import asyncio

import aiohttp

import json
import os



async def test_erpnext():

    url = os.getenv("ERPNEXT_URL", "https://rocotile.frappe.cloud")

    api_key = os.getenv("ERPNEXT_API_KEY")

    api_secret = os.getenv("ERPNEXT_API_SECRET")

    if not api_key or not api_secret:
        raise RuntimeError("Set ERPNEXT_API_KEY and ERPNEXT_API_SECRET before running this test.")

    

    auth = aiohttp.BasicAuth(api_key, api_secret)

    

    async with aiohttp.ClientSession(auth=auth) as session:

        async with session.get(

            f"{url}/api/method/frappe.client.get_list",

            params={

                "doctype": "Lead",

                "limit_page_length": 1

            },

            timeout=aiohttp.ClientTimeout(total=30)

        ) as response:

            print(f"Status: {response.status}")

            data = await response.json()

            print(f"Response: {json.dumps(data, indent=2)}")



asyncio.run(test_erpnext())

