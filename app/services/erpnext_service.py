
"""ERPNext CRM integration"""



import aiohttp

import logging

import json

import base64

from typing import Optional, Dict, Any



logger = logging.getLogger(__name__)





class ERPNextService:

    """ERPNext API client"""

    

    def __init__(self, url: str, api_key: str, api_secret: str):

        self.url = url

        self.api_key = api_key

        self.api_secret = api_secret

        

        auth_string = f"{api_key}:{api_secret}"

        encoded = base64.b64encode(auth_string.encode()).decode()

        self.auth_header = f"Basic {encoded}"

    

    

    # async def get_lead_by_phone(self, phone_number: str, product_enquired: Optional[str] = None) -> Optional[Dict]:

    #     """Get lead by phone number, optionally scoped by product enquired."""

    #     cleaned_phone = (
    #         phone_number
    #         .replace("+", "")
    #         .replace("-", "")
    #         .replace(" ", "")
    #     )[-10:]

    #     print("SEARCHING LEAD FOR =", cleaned_phone)

    #     lead_filters = [["whatsapp_no", "=", cleaned_phone]]


    #     if product_enquired:

    #         lead_filters.append(["custom_product_enquired", "=", product_enquired])

    #     filters = json.dumps(lead_filters)

        

    #     try:

    #         headers = {

    #             "Authorization": self.auth_header,

    #             "Accept": "application/json"

    #         }

            

    #         async with aiohttp.ClientSession() as session:

    #             async with session.get(

    #                 f"{self.url}/api/method/frappe.client.get_list",

    #                 params={

    #                     "doctype": "Lead",

    #                     "filters": filters,

    #                     "fields": '["name", "first_name", "email", "mobile_no", "custom_product_enquired"]',

    #                     "limit_page_length": 1

    #                 },

    #                 headers=headers,

    #                 timeout=aiohttp.ClientTimeout(total=30)

    #             ) as response:

                    

    #                 if response.status == 200:

    #                     data = await response.json()

    #                     leads = data.get("message", [])

    #                     print("ERP RESPONSE =", data)
    #                     print("FOUND LEADS =", leads)

    #                     if leads:

    #                         return await self.get_lead(leads[0]["name"])

                    

    #                 return None

        

    #     except Exception as e:

    #         logger.error(f"Error fetching lead: {str(e)}")

    #         return None


    #  get lead by phone method updated code below 2/06/2026
    async def get_lead_by_phone(self, phone_number: str, product_enquired: Optional[str] = None) -> Optional[Dict]:
        """Get lead by phone number, optionally scoped by product enquired."""

        digits_only = (
            phone_number
            .replace("+", "")
            .replace("-", "")
            .replace(" ", "")
        )
        last_10 = digits_only[-10:]

        print("SEARCHING LEAD FOR =", last_10)

        try:
            headers = {
                "Authorization": self.auth_header,
                "Accept": "application/json"
            }

            async with aiohttp.ClientSession() as session:

                for field in ["mobile_no", "whatsapp_no", "phone"]:

                    lead_filters = [[field, "=", last_10]]

                    if product_enquired:
                        lead_filters.append(["custom_product_enquired", "=", product_enquired])

                    filters = json.dumps(lead_filters)

                    # ── USE get_value INSTEAD OF get_list ──
                    async with session.get(
                        f"{self.url}/api/method/frappe.client.get_value",
                        params={
                            "doctype": "Lead",
                            "filters": filters,
                            "fieldname": '["name", "first_name", "mobile_no", "whatsapp_no", "custom_product_enquired"]',
                        },
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30)
                    ) as response:

                        if response.status == 200:
                            data = await response.json()
                            result = data.get("message")
                            print(f"SEARCH by {field} = {last_10} → result: {result}")

                            if result and result.get("name"):
                                print("LEAD FOUND via field =", field, "→", result.get("name"))
                                return await self.get_lead(result["name"])

                print("NO LEAD FOUND in any field for", last_10)
                return None

        except Exception as e:
            logger.error(f"Error fetching lead: {str(e)}")
            return None
  
    # get lead by phone method updated code above 2/06/2026

    

    async def get_lead(self, lead_id: str) -> Optional[Dict]:

        """Get lead details"""

        

        try:

            headers = {

                "Authorization": self.auth_header,

                "Accept": "application/json"

            }

            

            async with aiohttp.ClientSession() as session:

                async with session.get(

                    f"{self.url}/api/resource/Lead/{lead_id}",

                    headers=headers,

                    timeout=aiohttp.ClientTimeout(total=30)

                ) as response:

                    

                    if response.status == 200:

                        data = await response.json()

                        return data.get("data")

                    

                    return None

        

        except Exception as e:

            logger.error(f"Error fetching lead: {str(e)}")

            return None

    

    async def create_lead(

        self,

        name: str,

        phone: str,

        email: Optional[str] = None,

        source: str = "Whatsapp",

        product_enquired: str = "Bioman",

        customer_category: str = "B2C",

        sales_person: Optional[str] = None

    ) -> Dict:

        """Create new lead"""

        # ── DUPLICATE GUARD: check before creating ──
        existing = await self.get_lead_by_phone(phone, product_enquired=product_enquired)
        if existing:
            print(f"LEAD ALREADY EXISTS for {phone} [{product_enquired}], skipping create =", existing.get("name"))
            return existing
        # ── END GUARD ──

        
        clean_phone = phone[-10:]

        payload = {

            "doctype": "Lead",

            "first_name": name,

            "mobile_no": clean_phone,

            "whatsapp_no": clean_phone,

            "whatsapp_number": clean_phone,

            "email": email or f"contact@bioman.in",

            "source": source,

            "ai_lead_score": 20,

            "ai_stage": "Awareness",

            "custom_product_enquired": product_enquired,

            "custom_customer_category": customer_category

        }

        if sales_person:
            payload["custom_sales_person"] = sales_person

        

        try:

            headers = {

                "Authorization": self.auth_header,

                "Accept": "application/json",

                "Content-Type": "application/json"

            }

            

            async with aiohttp.ClientSession() as session:

                async with session.post(

                    f"{self.url}/api/resource/Lead",

                    json=payload,

                    headers=headers,

                    timeout=aiohttp.ClientTimeout(total=30)

                ) as response:

                    

                    # if response.status in [200, 201]:

                    #     data = await response.json()

                    #     logger.info(f"Created lead: {data['data']['name']}")

                    #     return data.get("data", {})

                    

                    # return {}

                    # Below code is updated on 1/06/2026
                    response_text = await response.text()

                    print("=================================")
                    print("CREATE LEAD STATUS =", response.status)
                    print("CREATE LEAD RESPONSE =", response_text)
                    print("=================================")

                    if response.status in [200, 201]:

                        data = await response.json()

                        logger.info(f"Created lead: {data['data']['name']}")

                        return data.get("data", {})

                    return {}

                    # Above code is changed in 1/06/2026

        

        except Exception as e:

            logger.error(f"Error creating lead: {str(e)}")

            return {}

    

    async def update_lead_score(self, lead_id: str, new_score: int) -> bool:

        """Update lead score"""

        

        from datetime import datetime

        

        payload = {

            "ai_lead_score": new_score,

            "last_ai_interaction": datetime.now().isoformat()

        }

        

        try:

            headers = {

                "Authorization": self.auth_header,

                "Accept": "application/json",

                "Content-Type": "application/json"

            }

            

            async with aiohttp.ClientSession() as session:

                async with session.put(

                    f"{self.url}/api/resource/Lead/{lead_id}",

                    json=payload,

                    headers=headers,

                    timeout=aiohttp.ClientTimeout(total=30)

                ) as response:

                    

                    if response.status in [200, 201]:

                        logger.info(f"Updated lead score: {new_score}")

                        return True

                    

                    return False

        

        except Exception as e:

            logger.error(f"Error updating score: {str(e)}")

            return False 
        

    #new agent status update code starts below***

    async def update_customer_reply_status(self, phone: str):

        
        """Update Opportunity status when customer replies"""

        try:

            last_10 = phone[-10:]

            filters = json.dumps([
                ["Opportunity", "contact_mobile", "like", f"%{last_10}%"]
            ])

            headers = {
                "Authorization": self.auth_header,
                "Accept": "application/json",
                "Content-Type": "application/json"
            }

            async with aiohttp.ClientSession() as session:

                # FIND OPPORTUNITY
                async with session.get(
                    f"{self.url}/api/method/frappe.client.get_list",
                    params={
                        "doctype": "Opportunity",
                        "filters": filters,
                        "fields": '["name"]',
                        "limit_page_length": 1
                    },
                    headers=headers
                ) as response:

                    data = await response.json()

                    opportunities = data.get("message", [])

                    if opportunities:

                        opportunity_name = opportunities[0]["name"]

                        # UPDATE STATUS
                        payload = {
                            "custom_agent_status": "Customer Replied"
                        }

                        async with session.put(
                            f"{self.url}/api/resource/Opportunity/{opportunity_name}",
                            json=payload,
                            headers=headers
                        ) as update_response:

                            update_data = await update_response.json()

                            logger.info(
                                f"{opportunity_name} updated as Customer Replied"
                            )

                            return update_data

            return None

        except Exception as e:

            logger.error(f"Reply Status Update Error: {str(e)}")
            return None
        

    # Below agent score update method starts- updated on 30/05/2026
    async def update_agent_score(self, phone: str, score: int):

        try:

            last_10 = phone[-10:]

            filters = json.dumps([
                ["Opportunity", "contact_mobile", "like", f"%{last_10}%"]
            ])

            headers = {
                "Authorization": self.auth_header,
                "Accept": "application/json",
                "Content-Type": "application/json"
            }

            async with aiohttp.ClientSession() as session:

                async with session.get(
                    f"{self.url}/api/method/frappe.client.get_list",
                    params={
                        "doctype": "Opportunity",
                        "filters": filters,
                        "fields": '["name"]',
                        "limit_page_length": 1
                    },
                    headers=headers
                ) as response:

                    data = await response.json()

                    opportunities = data.get("message", [])

                    if opportunities:

                        opportunity_name = opportunities[0]["name"]

                        payload = {
                            "custom_agent_score": score
                        }

                        async with session.put(
                            f"{self.url}/api/resource/Opportunity/{opportunity_name}",
                            json=payload,
                            headers=headers
                        ) as update_response:

                            logger.info(
                                f"{opportunity_name} score updated to {score}"
                            )

            return None

        except Exception as e:

            logger.error(
                f"Agent Score Update Error: {str(e)}"
            )

            return None

    async def get_lead_sales_person_contact(self, lead: Dict) -> Optional[Dict]:
        """Return assigned sales employee contact from Lead.custom_sales_person."""
        if not lead:
            return None

        sales_person_value = (
            lead.get("custom_sales_person")
            or lead.get("sales_person")
            or lead.get("sales_person_name")
            or ""
        )
        sales_person_value = str(sales_person_value).strip()
        if not sales_person_value:
            logger.warning("Lead %s has no custom_sales_person value", lead.get("name"))
            return None

        employee_fields = [
            "name",
            "first_name",
            "employee_name",
            "user_id",
            "company_email",
            "prefered_email",
            "custom_contact_number",
        ]

        def normalize_employee(employee: Dict) -> Optional[Dict]:
            if not employee:
                return None

            phone = employee.get("custom_contact_number")
            name = (
                employee.get("first_name")
                or employee.get("employee_name")
                or employee.get("name")
            )
            if not phone:
                logger.warning(
                    "Employee found for Lead.custom_sales_person=%s but no contact number | employee=%s",
                    sales_person_value,
                    employee,
                )
                return None

            return {
                "name": name,
                "phone": phone,
                "employee": employee.get("name"),
                "user_id": employee.get("user_id"),
            }

        async def get_employee_by_field(session, field: str, value: str) -> Optional[Dict]:
            filters = json.dumps([[field, "=", value]])
            async with session.get(
                f"{self.url}/api/method/frappe.client.get_value",
                params={
                    "doctype": "Employee",
                    "filters": filters,
                    "fieldname": json.dumps(employee_fields),
                },
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30)
            ) as response:
                if response.status != 200:
                    logger.warning(
                        "Employee lookup failed | field=%s | value=%s | status=%s | body=%s",
                        field,
                        value,
                        response.status,
                        (await response.text())[:300],
                    )
                    return None
                data = await response.json()
                return data.get("message")

        try:
            headers = {
                "Authorization": self.auth_header,
                "Accept": "application/json"
            }

            async with aiohttp.ClientSession() as session:
                candidate_values = [sales_person_value]

                # If custom_sales_person links to Sales Person, resolve its linked employee/user first.
                async with session.get(
                    f"{self.url}/api/method/frappe.client.get_value",
                    params={
                        "doctype": "Sales Person",
                        "filters": json.dumps([["name", "=", sales_person_value]]),
                        "fieldname": json.dumps(["name", "employee", "custom_employee", "user_id", "employee_name"]),
                    },
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30)
                ) as response:
                    if response.status == 200:
                        sales_person_doc = (await response.json()).get("message")
                        if sales_person_doc:
                            candidate_values.extend(
                                value for value in [
                                    sales_person_doc.get("employee"),
                                    sales_person_doc.get("custom_employee"),
                                    sales_person_doc.get("user_id"),
                                    sales_person_doc.get("employee_name"),
                                ]
                                if value
                            )

                seen = set()
                for value in candidate_values:
                    value = str(value).strip()
                    if not value or value in seen:
                        continue
                    seen.add(value)

                    for field in ["user_id", "name", "employee_name", "first_name", "company_email", "prefered_email"]:
                        employee = await get_employee_by_field(session, field, value)
                        contact = normalize_employee(employee)
                        if contact:
                            logger.info(
                                "Resolved sales person contact | lead=%s | custom_sales_person=%s | field=%s | employee=%s",
                                lead.get("name"),
                                sales_person_value,
                                field,
                                contact.get("employee"),
                            )
                            return contact

            logger.warning(
                "No employee contact found for Lead.custom_sales_person=%s | lead=%s",
                sales_person_value,
                lead.get("name"),
            )
            return None

        except Exception as e:
            logger.error(f"Sales person contact lookup error: {str(e)}")
            return None


    # Below is lead update code changed on 06/1/2026

    async def update_lead_information(
        self,
        phone: str,
        lead_name: str = None,
        city: str = None,
        pincode: str = None,
        customer_requirements: str = None,
        lead_id: str = None          # ← new optional param
    ):
        try:
            if lead_id:
                lead_name_id = lead_id
            else:
                lead = await self.get_lead_by_phone(phone)
                if not lead:
                    return None
                lead_name_id = lead.get("name")

            payload = {}

            if lead_name:
                payload["lead_name"] = lead_name
                payload["first_name"] = lead_name

            if city:
                payload["city"] = city

            if pincode:
                payload["custom_pincode"] = pincode

            if customer_requirements:
                payload["custom_customer_requirements"] = customer_requirements

            headers = {
                "Authorization": self.auth_header,
                "Accept": "application/json",
                "Content-Type": "application/json"
            }

            async with aiohttp.ClientSession() as session:

                async with session.put(
                    f"{self.url}/api/resource/Lead/{lead_name_id}",
                    json=payload,
                    headers=headers
                ) as response:

                    if response.status in [200, 201]:
                        logger.info(f"Lead Updated : {lead_name_id}")
                        return True

            return False

        except Exception as e:
            logger.error(f"Lead Update Error: {str(e)}")
            return False