from fastapi import APIRouter
from datetime import datetime, timedelta
import requests

from app.config import settings
from app.services.wati_service import WATIService
from app.services.erpnext_service import ERPNextService

router = APIRouter(
    prefix="/api/v1/drip",
    tags=["drip-followup"]
)

wati_service = WATIService(
    settings.WATI_TOKEN,
    settings.WATI_ENDPOINT
)

# Below changed on 30/05/2026
rocotile_wati_service = WATIService(
    settings.ROCOTILE_WATI_TOKEN,
    settings.ROCOTILE_WATI_ENDPOINT
)

erpnext_service = ERPNextService(
    settings.ERPNEXT_URL,
    settings.ERPNEXT_API_KEY,
    settings.ERPNEXT_API_SECRET
)


@router.get("/run")
async def run_drip_followup():

    today = datetime.now().strftime("%Y-%m-%d")

    headers = {
        "Authorization": erpnext_service.auth_header
    }

    filters = [
        ["Opportunity", "custom_agent_next_followup_date", "=", today],
        ["Opportunity", "status", "=", "Follow-up"],
        ["Opportunity", "custom_agent_status", "!=", "Customer Replied"]
    ]

    url = f"{settings.ERPNEXT_URL}/api/resource/Opportunity"

    response = requests.get(
        url,
        headers=headers,
        params={
            "filters": str(filters).replace("'", '"'),
            
            # "fields": '["name","title","contact_mobile","custom_followup_stage","opportunity_owner"]'
            # Below changed on 30/05/2026
            "fields": '["name","title","contact_mobile","custom_followup_stage","opportunity_owner","custom_product_enquired"]'

        }
    )

    opportunities = response.json().get("data", [])

    for opp in opportunities:

        
        mobile = opp.get("contact_mobile")
        stage = opp.get("custom_followup_stage")

        product = opp.get("custom_product_enquired")

        owner_email = opp.get("opportunity_owner")

        owner_name = "Sales Executive"

        if owner_email:

            user_response = requests.get(
                f"{settings.ERPNEXT_URL}/api/resource/User/{owner_email}",
                headers={
                    "Authorization": erpnext_service.auth_header
                }
            )

            user_data = user_response.json().get("data", {})

            owner_name = (
                user_data.get("first_name")
                or user_data.get("full_name")
                or "Sales Executive"
            )

        print("===================================")
        print("OPPORTUNITY =", opp.get("name"))
        print("RAW MOBILE =", mobile)
        print("STAGE =", stage)

        if not mobile:
            print("MOBILE NUMBER MISSING")
            continue

        mobile = str(mobile).replace("+", "").replace(" ", "")

        print("FORMATTED MOBILE =", mobile)

        # Below is changed on 30/05/2026

        template_name = ""
        next_stage = ""
        next_days = 7

        # ==========================
        # BIOMAN
        # ==========================

        if product == "Bioman STP":

            current_wati = wati_service
            broadcast_name = "Bioman Drip Followup"

            if stage == "Day1":
                template_name = "bioman_day1_followup"
                next_stage = "Day2"
                next_days = 1

            elif stage == "Day2":
                template_name = "bioman_day2_followup"
                next_stage = "Day4"
                next_days = 2

            elif stage == "Day4":
                template_name = "bioman_day4_followup"
                next_stage = "Weekly"
                next_days = 7

            elif stage == "Weekly":
                template_name = "bioman_weekly_followup"
                next_stage = "Weekly"
                next_days = 7

            else:
                continue

        # ==========================
        # ROCOTILE
        # ==========================

        elif product == "Rocotile":

            current_wati = rocotile_wati_service
            broadcast_name = "Rocotile Drip Followup"

            if stage == "Day1":
                template_name = "day1_followups"
                next_stage = "Day2"
                next_days = 1

            elif stage == "Day2":
                template_name = "rocotile_day2_followup"
                next_stage = "Day4"
                next_days = 2

            elif stage == "Day4":
                template_name = "rocotile_day4_followup"
                next_stage = "Weekly"
                next_days = 7

            elif stage == "Weekly":
                template_name = "rocotile_weekly_followup"
                next_stage = "Weekly"
                next_days = 7

            else:
                continue

        else:
            continue

        
        print("TEMPLATE NAME =", template_name)

        

        # SEND TEMPLATE
        # result = await wati_service.send_template_message(
        # Below is changed on 30/05/2026
        # result = await current_wati.send_template_message(
        #     whatsapp_id=mobile,
        #     template_name=template_name,
            
        #     # Below is changed on 30/05/2026
        #     broadcast_name=broadcast_name,
            

        #     parameters=[
        #         {
        #             "name": "1",
        #             "value": opp.get("title") or "Customer"
        #         },
        #         {
        #             "name": "2",
        #             "value": owner_name
        #         }
        #     ]
        # )

        # Below is changed on 30/05/2026
        # ROCOTILE TEMPLATE (Only {{1}})
        if product == "Rocotile":

            parameters = [
                {
                    "name": "1",
                    "value": opp.get("title") or "Customer"
                }
            ]

        # BIOMAN TEMPLATE ({{1}} and {{2}})
        else:

            parameters = [
                {
                    "name": "1",
                    "value": opp.get("title") or "Customer"
                },
                {
                    "name": "2",
                    "value": owner_name
                }
            ]

        result = await current_wati.send_template_message(
            whatsapp_id=mobile,
            template_name=template_name,
            broadcast_name=broadcast_name,
            parameters=parameters
        )

        # Above is changed on 30/05/2026



        print("===================================")
        print("WATI TEMPLATE RESULT =", result)
        print("===================================")

        if not result:
            print("WATI FAILED FOR =", mobile)


        # UPDATE NEXT FOLLOWUP DATE
        next_date = (
            datetime.now() + timedelta(days=next_days)
        ).strftime("%Y-%m-%d")

        update_payload = {
            "custom_followup_stage": next_stage,
            "custom_agent_next_followup_date": next_date
        }

        requests.put(
            f"{settings.ERPNEXT_URL}/api/resource/Opportunity/{opp['name']}",
            headers={
                "Authorization": erpnext_service.auth_header,
                "Content-Type": "application/json"
            },
            json=update_payload
        )

    return {
        "status": "success",
        "processed": len(opportunities)
    }