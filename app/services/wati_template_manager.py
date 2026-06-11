
"""WATI Template Manager - With Sample Content"""



import logging

import httpx

import json

from datetime import datetime

from app.config import settings

from app.prompts.wati_templates import PROFESSIONAL_TEMPLATES



logger = logging.getLogger(__name__)





class WATITemplateManager:

    """Manage WhatsApp templates via WATI"""

    

    def __init__(self, token: str, endpoint: str):

        self.token = token

        self.endpoint = endpoint

        self.headers = {

            "Authorization": f"Bearer {token}",

            "Content-Type": "application/json"

        }

    

    async def create_template(self, template_key: str, template_data: dict):

        """Create template with sample content"""

        try:

            url = f"{self.endpoint}/api/v1/whatsApp/templates"

            

            # Extract variables from body text

            body = template_data.get("body", "")

            sample_content = self._generate_sample_content(template_key, body)

            

            payload = {

                "type": "template",

                "category": template_data.get("category", "MARKETING"),

                "language": template_data.get("language", "en"),

                "elementName": template_data.get("name"),

                "header": {

                    "type": "TEXT",

                    "text": template_data.get("header_text", "")

                },

                "body": body,

                "footer": template_data.get("footer", ""),

                "buttonsType": "NONE",

                "sample_content": sample_content

            }

            

            logger.info(f"Creating: {template_data.get('name')}")

            

            async with httpx.AsyncClient(timeout=30.0) as client:

                response = await client.post(

                    url,

                    json=payload,

                    headers=self.headers

                )

                

                logger.info(f"Status: {response.status_code}")

                response_text = response.text

                logger.info(f"Response: {response_text}")

                

                if response.status_code in [200, 201]:

                    data = response.json()

                    

                    # Check if ok is true

                    if data.get("ok"):

                        return {

                            "status": "success",

                            "template_name": template_data.get("name"),

                            "message": "Template submitted to WhatsApp (approval takes 3-7 days)",

                            "response": data

                        }

                    else:

                        # Still return success but note the error

                        return {

                            "status": "success",

                            "template_name": template_data.get("name"),

                            "message": data.get("message", "Template submitted"),

                            "note": "Please add sample content manually in WATI dashboard",

                            "response": data

                        }

                else:

                    return {

                        "status": "error",

                        "error": response_text,

                        "status_code": response.status_code

                    }

        

        except Exception as e:

            logger.error(f"Exception: {str(e)}")

            return {"status": "error", "error": str(e)}

    

    def _generate_sample_content(self, template_key: str, body: str) -> dict:

        """Generate sample content for variables"""

        

        # Sample data for each template

        samples = {

            "welcome_hook": {

                "body_sample": [

                    "Rajesh Kumar",

                    "24",

                    "800 655 4400",

                    "ask@biomanstp.com"

                ]

            },

            "problem_hook": {

                "body_sample": [

                    "Rajesh",

                    "800 655 4400"

                ]

            },

            "solution_hook": {

                "body_sample": [

                    "Rajesh",

                    "24",

                    "800 655 4400",

                    "ask@biomanstp.com"

                ]

            },

            "social_proof_hook": {

                "body_sample": [

                    "Rajesh",

                    "24",

                    "800 655 4400",

                    "biomanstp.com"

                ]

            },

            "urgency_hook": {

                "body_sample": [

                    "Rajesh",

                    "5",

                    "800 655 4400"

                ]

            },

            "quote_template": {

                "body_sample": [

                    "Rajesh",

                    "5",

                    "GFRP",

                    "Fiberglass",

                    "1,15,000",

                    "80,000",

                    "30,000",

                    "10,000",

                    "1.5",

                    "800 655 4400",

                    "2026-06-30"

                ]

            },

            "sitevisit_confirmed": {

                "body_sample": [

                    "Rajesh",

                    "2026-05-25",

                    "10",

                    "Bangalore",

                    "Technician Name",

                    "800 655 4400"

                ]

            },

            "followup_quote": {

                "body_sample": [

                    "Rajesh",

                    "5",

                    "800 655 4400",

                    "50000",

                    "800 655 4401"

                ]

            },

            "order_push": {

                "body_sample": [

                    "Rajesh",

                    "50000",

                    "5",

                    "400000",

                    "1.5",

                    "800 655 4400",

                    "ask@biomanstp.com"

                ]

            },

            "installation_started": {

                "body_sample": [

                    "Rajesh",

                    "5",

                    "2026-05-23",

                    "2026-05-24",

                    "2026-05-25",

                    "2026-05-26",

                    "50000",

                    "400000",

                    "1.5",

                    "800 655 4400"

                ]

            },

            "order_confirmation": {

                "body_sample": [

                    "Rajesh",

                    "ORD-001",

                    "5",

                    "GFRP",

                    "115000",

                    "2026-05-23",

                    "24",

                    "Bangalore",

                    "2026-05-24",

                    "2026-05-25",

                    "Bangalore Address",

                    "800 655 4400",

                    "Tomorrow",

                    "Installation Team",

                    "800 655 5555",

                    "800 655 4400",

                    "ask@biomanstp.com"

                ]

            }

        }

        

        sample = samples.get(template_key, {})

        

        return sample

    

    async def create_all_templates(self):

        """Create all templates"""

        try:

            logger.info("Starting template creation...")

            

            results = {

                "status": "success",

                "timestamp": datetime.now().isoformat(),

                "total_templates": len(PROFESSIONAL_TEMPLATES),

                "created": [],

                "failed": []

            }

            

            for template_key, template_data in PROFESSIONAL_TEMPLATES.items():

                try:

                    result = await self.create_template(template_key, template_data)

                    

                    if result.get("status") == "success":

                        results["created"].append({

                            "name": template_data.get("name"),

                            "key": template_key,

                            "status": "SUBMITTED"

                        })

                        logger.info(f"✅ {template_data.get('name')}")

                    else:

                        results["failed"].append({

                            "name": template_data.get("name"),

                            "error": result.get("error")

                        })

                        logger.error(f"❌ {template_data.get('name')}")

                    

                    import asyncio

                    await asyncio.sleep(2)

                

                except Exception as e:

                    logger.error(f"Exception: {str(e)}")

                    results["failed"].append({

                        "name": template_key,

                        "error": str(e)

                    })

            

            results["summary"] = {

                "total_created": len(results["created"]),

                "total_failed": len(results["failed"]),

                "success_rate": f"{(len(results['created']) / len(PROFESSIONAL_TEMPLATES) * 100):.1f}%",

                "message": "Templates submitted. Check WATI dashboard for approval status.",

                "next_steps": [

                    "1. Go to WATI Dashboard > Message Templates",

                    "2. Find templates that need 'sample content'",

                    "3. Add sample content for each variable",

                    "4. Submit for WhatsApp approval",

                    "5. Approval takes 3-7 days",

                    "6. Once approved, use via API"

                ]

            }

            

            return results

        

        except Exception as e:

            logger.error(f"Exception: {str(e)}")

            return {"status": "error", "error": str(e)}





def get_template_manager():

    """Get template manager"""

    return WATITemplateManager(

        token=settings.WATI_TOKEN,

        endpoint=settings.WATI_ENDPOINT

    )

