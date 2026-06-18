"""Interakt WhatsApp API integration for test account rollout."""

import logging
from datetime import datetime

import aiohttp

logger = logging.getLogger(__name__)


class InteraktService:
    def __init__(self, api_key: str, base_url: str):
        self.api_key = api_key or ""
        self.base_url = (base_url or "https://api.interakt.ai").rstrip("/")

    async def send_message(self, whatsapp_id: str, message_text: str) -> dict:
        phone_number = "".join(filter(str.isdigit, str(whatsapp_id or "")))
        if phone_number.startswith("91") and len(phone_number) == 12:
            phone_number = phone_number[2:]

        if not self.api_key:
            return {"status": "error", "error": "INTERAKT_API_KEY is not configured"}
        if not phone_number:
            return {"status": "error", "error": "whatsapp_id is empty"}

        url = f"{self.base_url}/v1/public/message/"
        payload = {
            "countryCode": "+91",
            "phoneNumber": phone_number,
            "type": "Text",
            "data": {
                "message": message_text,
            },
        }
        headers = {
            "Authorization": f"Basic {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as response:
                    try:
                        data = await response.json(content_type=None)
                    except Exception:
                        data = {"raw_response": await response.text()}

                    if 200 <= response.status < 300:
                        logger.info("Interakt message sent to %s: %s", phone_number, data)
                        return {
                            "status": "success",
                            "message_id": data.get("id") or data.get("message_id"),
                            "response": data,
                            "timestamp": datetime.now().isoformat(),
                        }

                    logger.error(
                        "Interakt message error for %s: status=%s response=%s",
                        phone_number,
                        response.status,
                        data,
                    )
                    return {"status": "error", "error": data, "http_status": response.status}
        except Exception as exc:
            logger.error("Interakt send error: %s", exc)
            return {"status": "error", "error": str(exc)}


    async def send_button_message(self, whatsapp_id: str, message_text: str, buttons=None, footer: str = "") -> dict:
        """Send Interakt interactive quick-reply buttons, max 3 buttons."""

        phone_number = "".join(filter(str.isdigit, str(whatsapp_id or "")))
        if phone_number.startswith("91") and len(phone_number) == 12:
            phone_number = phone_number[2:]

        buttons = [str(button).strip()[:20] for button in (buttons or []) if str(button).strip()]
        buttons = buttons[:3]
        message_text = str(message_text or "").strip()
        if not buttons or not message_text:
            return await self.send_message(whatsapp_id, message_text)

        if not self.api_key:
            return {"status": "error", "error": "INTERAKT_API_KEY is not configured"}
        if not phone_number:
            return {"status": "error", "error": "whatsapp_id is empty"}

        url = f"{self.base_url}/v1/public/message/"
        headers = {
            "Authorization": f"Basic {self.api_key}",
            "Content-Type": "application/json",
        }

        base_payload = {
            "countryCode": "+91",
            "phoneNumber": phone_number,
            "type": "InteractiveButton",
        }
        button_objects = [
            {
                "type": "reply",
                "reply": {
                    "id": f"cta_{index + 1}",
                    "title": button,
                },
            }
            for index, button in enumerate(buttons)
        ]
        simple_button_objects = [
            {"id": f"cta_{index + 1}", "title": button}
            for index, button in enumerate(buttons)
        ]

        payloads = [
            {
                **base_payload,
                "data": {
                    "message": {
                        "type": "button",
                        "body": {"text": message_text},
                        "action": {"buttons": button_objects},
                        "footer": {"text": footer or ""},
                    }
                },
            },
            {
                **base_payload,
                "data": {
                    "message": {
                        "type": "interactive",
                        "interactive": {
                            "type": "button",
                            "body": {"text": message_text},
                            "action": {"buttons": button_objects},
                            "footer": {"text": footer or ""},
                        },
                    }
                },
            },
            {
                **base_payload,
                "data": {
                    "message": {
                        "type": "button",
                        "body": message_text,
                        "buttons": simple_button_objects,
                        "footer": footer or "",
                    }
                },
            },
        ]

        last_error = None
        errors = []
        try:
            async with aiohttp.ClientSession() as session:
                for index, payload in enumerate(payloads, start=1):
                    async with session.post(
                        url,
                        json=payload,
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as response:
                        try:
                            data = await response.json(content_type=None)
                        except Exception:
                            data = {"raw_response": await response.text()}

                        if 200 <= response.status < 300 and data.get("result") is not False:
                            logger.info(
                                "Interakt button message sent to %s with payload variant %s: %s",
                                phone_number,
                                index,
                                data,
                            )
                            return {
                                "status": "success",
                                "message_id": data.get("id") or data.get("message_id"),
                                "response": data,
                                "timestamp": datetime.now().isoformat(),
                                "payload_variant": index,
                            }

                        last_error = {"status": response.status, "response": data, "payload_variant": index}
                        errors.append(last_error)
                        logger.error(
                            "Interakt button variant %s error for %s: status=%s response=%s",
                            index,
                            phone_number,
                            response.status,
                            data,
                        )

                    if last_error and last_error.get("status") not in (400, 422):
                        break

            return {
                "status": "error",
                "error": last_error.get("response") if last_error else "unknown",
                "http_status": last_error.get("status") if last_error else None,
                "payload_variant": last_error.get("payload_variant") if last_error else None,
                "variant_errors": errors,
            }
        except Exception as exc:
            logger.error("Interakt button send error: %s", exc)
            return {"status": "error", "error": str(exc)}
