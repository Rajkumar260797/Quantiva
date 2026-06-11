
import requests

import base64
import os



url = os.getenv("ERPNEXT_URL", "https://erp.itgenie.online")

api_key = os.getenv("ERPNEXT_API_KEY")

api_secret = os.getenv("ERPNEXT_API_SECRET")

if not api_key or not api_secret:
    raise RuntimeError("Set ERPNEXT_API_KEY and ERPNEXT_API_SECRET before running this test.")



# Create basic auth header

auth_string = f"{api_key}:{api_secret}"

encoded = base64.b64encode(auth_string.encode()).decode()



headers = {

    "Authorization": f"Basic {encoded}",

    "Accept": "application/json"

}



# Test API call

response = requests.get(

    f"{url}/api/method/frappe.client.get_list",

    params={

        "doctype": "Lead",

        "limit_page_length": 1

    },

    headers=headers,

    timeout=30

)



print(f"Status: {response.status_code}")

print(f"Response: {response.text[:200]}")

