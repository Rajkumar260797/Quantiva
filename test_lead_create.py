
import requests

import base64

import json
import os



url = os.getenv("ERPNEXT_URL", "https://erp.itgenie.online")

api_key = os.getenv("ERPNEXT_API_KEY")

api_secret = os.getenv("ERPNEXT_API_SECRET")

if not api_key or not api_secret:
    raise RuntimeError("Set ERPNEXT_API_KEY and ERPNEXT_API_SECRET before running this test.")



auth_string = f"{api_key}:{api_secret}"

encoded = base64.b64encode(auth_string.encode()).decode()



headers = {

    "Authorization": f"Basic {encoded}",

    "Accept": "application/json",

    "Content-Type": "application/json"

}



payload = {

    "doctype": "Lead",

    "first_name": "Test Customer",

    "mobile_no": "919876543210",

    "whatsapp_no": "919876543210",

    "whatsapp_number": "919876543210",

    "email": "test@example.com",

    "source": "WhatsApp AI Agent",

    "ai_lead_score": 20,

    "ai_stage": "Awareness",

    "custom_product_enquired": "Bioman",

    "custom_customer_category": "B2C"

}



response = requests.post(

    f"{url}/api/resource/Lead",

    json=payload,

    headers=headers,

    timeout=30

)



print(f"Status: {response.status_code}")

print(f"Response: {json.dumps(response.json(), indent=2)}")

