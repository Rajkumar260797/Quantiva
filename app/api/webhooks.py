"""WATI webhook handlers - INTERACTIVE SALES AGENT WITH CONTEXT EXTRACTION"""

from fastapi import APIRouter, Request
import logging
import time
import asyncio
from app.config import settings
from app.services.wati_service import WATIService
from app.services.interakt_service import InteraktService
from app.services.erpnext_service import ERPNextService
from app.services.openai_service import OpenAIService
from app.services.context_extractor import ConversationContextExtractor, RocotileConversationContextExtractor, DsignDoorsConversationContextExtractor, TimbeConversationContextExtractor
from app.prompts.bioman_knowledge import BIOMAN_KNOWLEDGE
from app.prompts.bioman_septic_knowledge import BIOMAN_SEPTIC_KNOWLEDGE
from app.prompts.rocotile_knowledge import ROCOTILE_KNOWLEDGE
from app.prompts.dsigndoors_knowledge import DSIGNDOORS_KNOWLEDGE
from app.prompts.timbe_knowledge import TIMBE_KNOWLEDGE
import requests
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import re

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["webhooks"])

wati_service = WATIService(settings.WATI_TOKEN, settings.WATI_ENDPOINT)
rocotile_wati_service = WATIService(
    settings.ROCOTILE_WATI_TOKEN or settings.WATI_TOKEN,
    settings.ROCOTILE_WATI_ENDPOINT or settings.WATI_ENDPOINT
)
dsigndoors_wati_service = WATIService(
    settings.DSIGNDOORS_WATI_TOKEN or settings.WATI_TOKEN,
    settings.DSIGNDOORS_WATI_ENDPOINT or settings.WATI_ENDPOINT
)
timbe_wati_service = WATIService(
    settings.TIMBE_WATI_TOKEN or settings.WATI_TOKEN,
    settings.TIMBE_WATI_ENDPOINT or settings.WATI_ENDPOINT
)
interakt_service = InteraktService(
    settings.INTERAKT_API_KEY or "",
    settings.INTERAKT_BASE_URL
)
erpnext_service = ERPNextService(
    settings.ERPNEXT_URL,
    settings.ERPNEXT_API_KEY,
    settings.ERPNEXT_API_SECRET
)

# ✓ CHANGED: Use Ollama instead of Claude
openai_service = None
interakt_test_history: dict = {}
INTERAKT_BIOMAN_BRAND_NAME = "Bioman"
INTERAKT_BIOMAN_PRODUCT_ENQUIRED = "Bioman"
# Removed persistent global conversation_history and customer_context
# Will load from database each time instead

# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# ANTI-SPAM GUARDS
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

# 1. Dedup: remember every whatsappMessageId we already processed
#    Keeps last 1000 entries to avoid unbounded growth
processed_message_ids: set = set()
processed_message_ids_order: list = []   # to evict oldest when > 1000

# 2. Per-customer cooldown: track when we last sent a reply
#    { mobile_number → unix_timestamp_of_last_reply }
last_reply_time: dict = {}
REPLY_COOLDOWN_SECONDS = 4   # min gap between two AI replies to same customer

# 3. Stale message threshold: ignore customer messages older than this
MAX_MESSAGE_AGE_SECONDS = settings.MAX_MESSAGE_AGE_SECONDS  # messages older than this won't trigger AI



CALL_CTA_INTERVAL = 3
CALL_CTA_START_HOUR = 6
CALL_CTA_END_HOUR = 22
CALL_CTA_END_MINUTE = 30
BRAND_CALL_NUMBERS = {
    "Bioman": "+91 80065 54400",
    "Rocotile": "+91 72997 72997",
    "D'sign Doors": "+91 77095 77095",
    "Timbe": "+91 93839 93839",
}


def _is_call_cta_allowed_now() -> bool:
    now = datetime.now(ZoneInfo(settings.SCHEDULER_TIMEZONE or "Asia/Kolkata"))
    current_minutes = now.hour * 60 + now.minute
    start_minutes = CALL_CTA_START_HOUR * 60
    end_minutes = CALL_CTA_END_HOUR * 60 + CALL_CTA_END_MINUTE
    return start_minutes <= current_minutes < end_minutes


def _digits_only(value: str) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _append_call_cta_if_due(message_text: str, brand_name: str, outgoing_count: int) -> str:
    if not _is_call_cta_allowed_now():
        return message_text

    next_reply_number = int(outgoing_count or 0) + 1
    if next_reply_number % CALL_CTA_INTERVAL != 0:
        return message_text

    phone_number = BRAND_CALL_NUMBERS.get(brand_name)
    if not phone_number:
        return message_text

    phone_digits = _digits_only(phone_number)
    message_digits = _digits_only(message_text)
    if phone_digits and phone_digits in message_digits:
        return message_text

    return f"{message_text.rstrip()}\n\nNeed human help? Tap to call: {phone_number}"


CTA_BUTTON_LABELS = ["Call Sales", "Visit Website", "Book Site Visit"]
BRAND_WEBSITES = {
    "Bioman": "biomanstp.com",
    "Rocotile": "rocotile.com",
    "D'sign Doors": "dsigndoors.com",
    "Timbe": "timbe.in",
}


def _brand_cta_buttons(brand_name: str, message_text: str = "") -> list:
    text = _normalize_text(message_text).lower()

    # Sales policy: buttons are shortcuts, not the conversation. Keep normal discovery text-only.
    if "which day works" in text or "choose a day" in text:
        return ["Today", "Tomorrow", "This Week"]

    if "choose preferred time" in text or "preferred time slot" in text:
        return ["Morning", "Afternoon", "Evening"]

    if "site visit request noted" in text:
        return ["Call Sales", "Ask Question"]

    if (
        "price" in text
        or "quote" in text
        or "cost" in text
        or "talk to sales" in text
        or "connect you" in text
        or "site visit" in text and "which day" not in text
    ):
        return ["Call Sales", "Book Visit"]

    return []


def _brand_website(brand_name: str, website_override: str = "") -> str:
    return website_override or BRAND_WEBSITES.get(brand_name, "")


def _default_sales_person_for_product(product_enquired: str) -> str:
    product_key = _normalize_text(product_enquired).lower()
    if product_key == "rocotile":
        return settings.ERPNEXT_ROCOTILE_SALES_PERSON or settings.ERPNEXT_DEFAULT_SALES_PERSON or ""
    if product_key in {"d'sign doors", "dsign doors", "design doors", "designdoors"}:
        return settings.ERPNEXT_DSIGNDOORS_SALES_PERSON or settings.ERPNEXT_DEFAULT_SALES_PERSON or ""
    if product_key == "timbe":
        return settings.ERPNEXT_TIMBE_SALES_PERSON or settings.ERPNEXT_DEFAULT_SALES_PERSON or ""
    return settings.ERPNEXT_BIOMAN_SALES_PERSON or settings.ERPNEXT_DEFAULT_SALES_PERSON or ""




def _normalize_button_reply_text(message_text: str) -> str:
    text = _normalize_text(message_text)
    if not text or not text.startswith("{"):
        return text

    try:
        payload = json.loads(text)
    except Exception:
        return text

    if not isinstance(payload, dict):
        return text

    button_reply = payload.get("button_reply") or payload.get("buttonReply")
    if isinstance(button_reply, dict):
        return _normalize_text(
            button_reply.get("title")
            or button_reply.get("text")
            or button_reply.get("displayText")
            or button_reply.get("id")
            or text
        )

    interactive = payload.get("interactive")
    if isinstance(interactive, dict):
        nested_reply = interactive.get("button_reply") or interactive.get("buttonReply")
        if isinstance(nested_reply, dict):
            return _normalize_text(
                nested_reply.get("title")
                or nested_reply.get("text")
                or nested_reply.get("displayText")
                or nested_reply.get("id")
                or text
            )

    return text

def _button_cta_reply(brand_name: str, message_text: str, website_override: str = "") -> str:
    text = _normalize_button_reply_text(message_text).lower()
    phone_number = BRAND_CALL_NUMBERS.get(brand_name)
    website = _brand_website(brand_name, website_override)

    if text in {"call sales", "talk to expert", "call", "sales"} and phone_number:
        return (
            f"Sure. You can call our sales team here: {phone_number}\n\n"
            "If you share your city and requirement, I can also guide the next step here."
        )

    if text in {"visit website", "website", "visit site"} and website:
        return (
            f"Sure. Please visit {website} for more details.\n\n"
            "Share your property type and city, and I can guide the suitable option too."
        )

    if text in {"book site visit", "schedule site visit", "site visit", "book visit"}:
        return (
            "Sure, I can help with a site visit.\n\n"
            "Which day works for you?"
        )

    if text in {"today", "tomorrow", "this week"}:
        return (
            f"Noted for {message_text.strip()}.\n\n"
            "Please choose preferred time slot."
        )

    if text in {"morning", "afternoon", "evening"}:
        return (
            f"Site visit request noted for {message_text.strip()}.\n\n"
            "Please share your city/area and property type, and our team will confirm the visit."
        )

    if text in {"ask question", "question", "continue chat"}:
        return "Sure, please type your question here."

    return ""


async def _send_wati_message_with_cta(selected_wati_service, whatsapp_id: str, message_text: str, brand_name: str) -> dict:
    message_text = _normalize_text(message_text)
    if not message_text:
        logger.warning("Blank AI response for %s; sending fallback text", whatsapp_id)
        message_text = (
            "Thanks for sharing. Please tell me your requirement, city, and approximate size, "
            "and I will guide the next step."
        )

    buttons = _brand_cta_buttons(brand_name, message_text)
    if hasattr(selected_wati_service, "send_button_message"):
        button_result = await selected_wati_service.send_button_message(
            whatsapp_id=whatsapp_id,
            message_text=message_text,
            buttons=buttons,
            footer=brand_name,
        )
        if button_result.get("status") == "success":
            return button_result
        logger.warning("CTA button send failed for %s; falling back to text: %s", whatsapp_id, button_result)

    return await selected_wati_service.send_message(
        whatsapp_id=whatsapp_id,
        message_text=message_text,
    )


async def _send_interakt_message_with_cta(whatsapp_id: str, message_text: str) -> dict:
    buttons = _brand_cta_buttons("Bioman", message_text)
    if hasattr(interakt_service, "send_button_message"):
        button_result = await interakt_service.send_button_message(
            whatsapp_id=whatsapp_id,
            message_text=message_text,
            buttons=buttons,
            footer="Bioman",
        )
        if button_result.get("status") == "success":
            return button_result
        logger.warning("Interakt CTA button send failed for %s; falling back to text: %s", whatsapp_id, button_result)

    return await interakt_service.send_message(
        whatsapp_id=whatsapp_id,
        message_text=message_text,
    )

# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# EVENT CLASSIFICATION
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

SKIP_EVENTS = {
    "sessionMessageSent_v2",
    "templateMessageSent_v2",
    "sentMessageDELIVERED_v2",
    "sentMessageREAD_v2",
}

OUTGOING_SENT_EVENTS = {
    "sessionMessageSent",
    "templateMessageSent",
}

STATUS_UPDATE_EVENTS = {
    "sentMessageDELIVERED": "Delivered",
    "sentMessageREAD":      "Read",
}

FAILED_MESSAGE_EVENTS = {
    "sessionMessageFailed",
    "templateMessageFailed",
}

# whatsappMessageId → mobile_number (for status updates that lack waId)
message_id_to_mobile: dict = {}


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _is_placeholder_lead_name(name: str, whatsapp_id: str) -> bool:
    cleaned_name = _normalize_text(name).lower()
    cleaned_phone = re.sub(r"\D", "", str(whatsapp_id or ""))
    if not cleaned_name:
        return True
    if cleaned_name in {"new customer", "customer", "unknown"}:
        return True
    return bool(cleaned_phone and re.sub(r"\D", "", cleaned_name) == cleaned_phone[-10:])


def _latest_customer_answer_after_question(history: list, brand_name: str, keywords: list) -> str:
    waiting_for_answer = False
    latest_answer = None

    for msg in history:
        if msg.startswith(f"{brand_name}:"):
            bot_text = msg.replace(f"{brand_name}:", "", 1).strip().lower()
            waiting_for_answer = any(keyword in bot_text for keyword in keywords)
        elif msg.startswith("Customer:") and waiting_for_answer:
            answer = _normalize_text(msg.replace("Customer:", "", 1))
            if answer:
                latest_answer = answer
            waiting_for_answer = False

    return latest_answer


def _looks_like_short_location(value: str) -> bool:
    text = _normalize_text(value)
    if not text or re.search(r"\d", text):
        return False
    if text.lower() in {"hi", "hello", "hey", "yes", "no", "ok", "okay", "thanks", "thank you", "price", "rate"}:
        return False
    return 1 <= len(text.split()) <= 4


def _looks_like_lead_city(value: str) -> bool:
    text = _normalize_text(value)
    lower_text = text.lower()
    if not text or re.search(r"\d", text):
        return False
    if len(text.split()) > 4 or len(text) > 40:
        return False

    non_location_keywords = {
        "door", "doors", "window", "windows", "hardware", "accessories",
        "bedroom", "bathroom", "pooja", "kitchen", "balcony", "terrace",
        "entrance", "main door", "wpc", "frp", "teak", "wood", "steel",
        "upvc", "aluminium", "sliding", "casement", "fixed", "quantity",
        "pieces", "pcs", "nos", "size", "measurement", "renovation",
        "replacement", "construction", "showroom", "visit",
    }
    if any(keyword in lower_text for keyword in non_location_keywords):
        return False

    return True


def _location_question_keywords_for_brand(brand_name: str) -> list:
    if brand_name in {"D'sign Doors", "Timbe"}:
        return ["city", "location", "site location", "site located", "located in", "which city"]
    return ["city", "area", "location", "site located", "located in"]


def _conversation_repeat_guard(
    brand_name: str,
    context_formatted: str,
    missing_fields: list,
    history: list,
) -> str:
    next_missing = missing_fields[0] if missing_fields else "none"
    answered_fields = context_formatted if context_formatted != "No information collected yet" else "None yet"
    recent_history = "\n".join(history[-12:]) if history else "No previous messages"

    return f"""
CONVERSATION MEMORY CHECK - MUST FOLLOW:
Before replying, check the WhatsApp conversation history and the collected inputs below.
Do not ask again for any field already present in ALREADY PROVIDED CUSTOMER INPUTS.
If the latest customer message answers a question, treat it as provided and continue to the next missing field.
Ask only the NEXT MISSING FIELD unless the customer asked a direct side question.
If NEXT MISSING FIELD is "none", do not ask qualification questions again; summarise and move to quote/sales/showroom/site-visit next step.

ALREADY PROVIDED CUSTOMER INPUTS:
{answered_fields}

NEXT MISSING FIELD:
{next_missing}

RECENT WHATSAPP CONVERSATION:
{recent_history}
"""


def _incoming_message_type(data: dict) -> str:
    return _normalize_text(
        data.get("type")
        or data.get("messageType")
        or data.get("mediaType")
        or "Text"
    ).title()


def _extract_incoming_message_text(data: dict) -> str:
    text_keys = {
        "text",
        "body",
        "title",
        "buttontext",
        "button_text",
        "buttonreplytext",
        "replybuttontext",
        "listreplytitle",
        "selectedbuttontext",
        "selectedrowtitle",
    }

    def find_text(value, parent_key=""):
        if isinstance(value, dict):
            for key, nested_value in value.items():
                cleaned_key = str(key or "").replace("-", "_").lower()
                found = find_text(nested_value, cleaned_key)
                if found:
                    return found
        elif isinstance(value, list):
            for item in value:
                found = find_text(item, parent_key)
                if found:
                    return found
        elif isinstance(value, str):
            candidate = _normalize_text(value)
            if parent_key in text_keys and candidate:
                return candidate
        return ""

    return find_text(data)


def _is_text_incoming_message(data: dict, message_text: str) -> bool:
    if not _normalize_text(message_text):
        return False

    media_message_types = {
        "image", "photo", "picture", "audio", "voice", "video",
        "file", "document", "sticker", "location", "contact",
    }
    return _incoming_message_type(data).lower() not in media_message_types


def _is_image_incoming_message(data: dict) -> bool:
    message_type = _incoming_message_type(data).lower()
    return message_type in {"image", "photo", "picture"}


def _extract_media_url(data: dict) -> str:
    media_url_keys = {
        "mediaurl",
        "media_url",
        "fileurl",
        "file_url",
        "sourceurl",
        "source_url",
        "downloadurl",
        "download_url",
        "url",
        "link",
        "data",
        "media",
        "image",
        "file",
        "attachment",
    }

    def find_url(value, parent_key=""):
        if isinstance(value, dict):
            for key, nested_value in value.items():
                cleaned_key = str(key or "").replace("-", "_").lower()
                found = find_url(nested_value, cleaned_key)
                if found:
                    return found
        elif isinstance(value, list):
            for item in value:
                found = find_url(item, parent_key)
                if found:
                    return found
        elif isinstance(value, str):
            candidate = value.strip()
            if parent_key in media_url_keys and candidate.startswith(("http://", "https://", "data:image/")):
                return candidate
        return ""

    return find_url(data)


def _format_incoming_message_for_erp(message_text: str, message_type: str, media_url: str = "") -> str:
    normalized_type = _normalize_text(message_type) or "Message"
    normalized_text = _normalize_text(message_text)
    normalized_media_url = str(media_url or "").strip()

    if normalized_media_url:
        parts = [f"[{normalized_type} message]", f"Media URL: {normalized_media_url}"]
        if normalized_text:
            parts.append(f"Caption/Text: {normalized_text}")
        return "\n".join(parts)

    return normalized_text or f"[{normalized_type} message]"


def _unsupported_media_reply(brand_name: str) -> str:
    return (
        f"Sorry, {brand_name} could not read this image/audio/file clearly. "
        "Please try again or type your requirement as a text message."
    )


def _is_sales_person_request(message_text: str) -> bool:
    text = _normalize_text(message_text).lower()
    if not text:
        return False

    direct_patterns = [
        r"\b(?:talk|speak|call|connect|contact)\s+(?:to|with)?\s*(?:a\s+|the\s+|your\s+|sales\s+)?(?:sales\s+)?(?:person|executive|team|staff|agent|human)\b",
        r"\b(?:sales\s+person|salesperson|sales\s+executive|sales\s+team|human\s+help|human\s+support)\b",
        r"\b(?:arrange|need|want)\s+(?:a\s+)?(?:callback|call\s+back)\b",
        r"\bcan\s+i\s+(?:talk|speak|call)\b",
    ]
    return any(re.search(pattern, text) for pattern in direct_patterns)


def _sales_person_handoff_reply(brand_name: str, customer_name: str, sales_contact: dict = None) -> str:
    display_name = _normalize_text(customer_name).title() if customer_name else ""
    greeting = f"Sure, {display_name}." if display_name else "Sure."

    if sales_contact and sales_contact.get("phone"):
        sales_name = sales_contact.get("name") or "our sales person"
        return (
            f"{greeting} You can talk to {sales_name}: {sales_contact['phone']}\n\n"
            "I have your enquiry details here, so they can help you directly."
        )

    phone_number = BRAND_CALL_NUMBERS.get(brand_name)
    if phone_number:
        return (
            f"{greeting} You can talk to our sales team here: {phone_number}\n\n"
            "I have your enquiry details here, so they can help you directly."
        )

    return f"{greeting} I will connect you with our sales team. Please share your preferred call time."


def _is_unrelated_vendor_service_pitch(message_text: str, brand_name: str) -> bool:
    if brand_name != "Rocotile":
        return False

    text = _normalize_text(message_text).lower()
    if not text:
        return False

    logistics_keywords = {
        "lorry", "roadlines", "roadline", "truck", "transport", "transporter",
        "gadi", "gaadi", "vehicle", "ton", "tons", "freight", "load", "loading",
    }
    vendor_offer_keywords = {
        "available", "service", "services", "supply", "supplier", "contact",
        "office", "all india", "24 hours", "24hrs", "24x7",
    }
    rocotile_need_keywords = {
        "rocotile", "roof", "terrace", "tile", "tiles", "cooling", "heat",
        "leakage", "waterproof", "waterproofing", "sqft", "sq ft", "square feet",
    }

    has_logistics = any(keyword in text for keyword in logistics_keywords)
    has_vendor_offer = any(keyword in text for keyword in vendor_offer_keywords)
    has_phone = bool(re.search(r"\b\d{10,12}\b", re.sub(r"[^\d\s]", " ", text)))
    has_capacity_pitch = bool(re.search(r"\b\d{2,3}\s*(?:ton|tons)\b", text))
    mentions_rocotile_need = any(keyword in text for keyword in rocotile_need_keywords)

    return has_logistics and (has_vendor_offer or has_phone or has_capacity_pitch) and not mentions_rocotile_need


def _unrelated_vendor_reply(message_text: str, brand_name: str) -> str:
    if brand_name == "Rocotile" and re.search(r"\b(lorry|roadlines?|truck|transport|gadi|gaadi)\b", message_text, re.IGNORECASE):
        return (
            "Good morning. Thank you for sharing your lorry service details.\n\n"
            "This is Rocotile sales for roof cooling tiles. We do not have any lorry requirement at the moment. "
            "If we need transport support, our team will contact you."
        )

    return (
        f"Thank you for sharing the details. This is {brand_name} sales, so we handle only customer enquiries for our products. "
        "If we have any requirement for your service, our team will contact you."
    )


# Qualification script used inside the AI prompt. Keep this deterministic so the
# assistant asks in the same order for every WhatsApp lead.
BIOMAN_SALES_FLOW_RULES = """
STRICT SALES FLOW:
1. Ask customer name.
2. Ask city/area.
OPENING MESSAGE RULE:
- The first reply must not be just "What is your name?".
- Start with Bioman's core value in one friendly line: non-electric BioSTP, no operator, low maintenance, PCB-norm wastewater treatment, reusable treated water.
- Mention the customer pain you solve in plain words: smell, high running cost, compliance pressure, operator headache, or water reuse.
- Then ask name.
- Example: "Hi, this is Bioman. We help treat wastewater without electricity or operators, reducing smell, running cost, and compliance headaches. May I know your name?"

3. Ask project/place type: apartment, villa, hospital, factory, hotel, school/college, commercial, etc.
4. Ask usage members: exact number of people/users now and future if possible.
5. Ask usage/wastewater type: toilet only/blackwater, shower+kitchen/greywater, all water/combined, laundry wastewater, or other process wastewater.
6. Only after project type and usage type are known, calculate recommended tank capacity/load before asking space.
7. Calculate the approximate sqft required from the capacity/space guide, then ask whether that sqft is available. Do not ask the customer to estimate space first.
8. Ask crane accessibility: Can a 2-5 ton crane reach the site? If customer is unsure, explain how to check and offer site visit/sales verification; do not mark it as Yes.
9. Ask when they require the tank/installation.
10. After qualification, ask a softer next-step question only once: "Is anything blocking you now, like space, crane access, pricing, approval, installation, or timeline?"
11. If they say nothing is blocking them, do not ask the blocked/stuck question again. Move to sales connection and site visit.

INTERACTIVE PAIN-POINT HOOKS:
Use this pattern during discovery: acknowledge their project, name the likely pain point, give Bioman's solution in one line, then ask the next strict question.
Formula: "For [site type], the main issue is usually [pain]. Bioman helps by [solution]. [next strict question]"
Never send a bare form question after project type is known. Every discovery reply after project type must include a hook line plus the next strict question.

Common pain points and solution hooks:
- Apartment/Gated community: high EB bills, operator dependency, odor complaints, resident complaints, PCB compliance. Solution: non-electric, no operator, odor-free treated water for flushing/gardening.
- Hospital: compliance pressure, hygiene, laundry/process wastewater, odor, urgent inspection deadlines. Solution: stable wastewater treatment as per PCB norms, site-verified design, treated water reuse/discharge planning.
- Hotel/Resort: guest complaints from odor/noise, high water use, reuse for gardening/flushing. Solution: silent non-electric treatment and reusable treated water.
- Factory/Warehouse: compliance notices, process wastewater clarity, space/crane feasibility. Solution: technical site visit, custom KLD design, PCB-norm execution.
- School/College/Hostel: safety, simple maintenance, no operator headache. Solution: low-maintenance non-electric STP with reuse for gardening/flushing.
- Villa/Farmhouse: septic smell, tanker cost, low maintenance need. Solution: compact BioSTP with no electricity and minimal maintenance.

Pain-point discovery:
- Infer likely pain from project type and mention it in the hook. If the customer has not stated a pain point, do not wait; use the common pain point for that site type.
- You may ask ONE light pain question after the next strict question only if the message stays short: "Main issue is smell, running cost, compliance, reuse, or urgent installation?"
- Do not let pain-point discovery block the strict flow. If a required field is missing, ask the required field at the end of the same message.
- If the customer asks budget/process/benefits, answer with a pain-point-specific benefit, then continue the flow.

CAPACITY AND SPACE GUIDE:
- 1KL: 10-15 members, approx 8-10 sq ft.
- 2KL: 20-30 members, approx 10-12 sq ft.
- 3KL: 35-45 members, approx 15-20 sq ft.
- 5KL: 60-75 members, approx 20-30 sq ft.
- 10KL: 120-150 members, approx 35-50 sq ft. For 150 members, recommend 10KL unless future load needs a higher custom design.
- 15KL System: approx 50-75 sq ft.
- 20KL System: approx 70-100 sq ft.
- 30KL System: approx 105-150 sq ft.
- 50KL System: approx 175-250 sq ft.
- Above 50KL/custom load: estimate approx 3.5-5 sq ft per KL/day, then ask if that range is available. Example: 80 KLD needs about 280-400 sq ft; 120 KLD needs about 420-600 sq ft; 100 KLD needs about 350-500 sq ft; 150 KLD needs about 525-750 sq ft.
- Above 150 members: DO NOT guess 15KL/20KL/30KL from the small-tank guide. Calculate rough KLD from project type + usage type + members, choose a supported capacity if it fits, otherwise say custom higher-capacity system. Never recommend 50KL for 150 members.
- Explain the process when asking space: wastewater enters settler, anaerobic reactor, biofilter/reed bed, disinfection, then reuse/disposal. Keep it concise.
- For large projects, explain rough sewage load as members x expected LPCD at the first capacity/space reply, but only after wastewater type is collected. Example: 150 members fits the 10KL guide unless future load/design requires higher; 250 people at 100-150 LPCD is about 25-37.5 KLD; 800 people is about 80-120 KLD.
- For large all-water projects, do not say 50 sqft is enough or might be adequate. Calculate the required sqft range and ask if that range is available.
- Use the next higher size if the customer is between small-tank ranges or asks for future growth.
- Mention final capacity only when it is supported. Do not explain internal tank combinations.

ANSWERING SIDE QUESTIONS:
- If the customer asks other details, answer briefly using the knowledge base, then return to the first missing flow question.
- Never assume usage type. If the customer has not said toilet only, greywater, combined/all water, laundry wastewater, or another wastewater type, ask usage type before capacity/space. Laundry wastewater is a valid answer; do not force it back into toilet/shower/all-water options.
- Hospital/medical waste: Bioman BioSTP handles sewage and wastewater. Do not claim to treat biomedical/clinical solid waste. If customer says medical waste, clarify politely: "Do you mean biomedical/clinical waste, or hospital wastewater such as laundry/toilet/process wastewater?"
- Hospital beds: A bed count is useful sizing context, but do not convert beds directly into KL without wastewater type/load. For laundry wastewater, ask laundry volume/load count per day if needed and recommend technical/site verification.
- If the customer challenges sizing or space, acknowledge it and correct yourself. Explain that final capacity and space depend on project type, usage type, LPCD/load, discharge norms, and site layout. Still give rough KLD and an approximate required sqft range from the guide, then ask if that range is available.
- Pricing: Only quote exact prices listed in the knowledge base for 1KL/2KL/3KL/5KL/10KL tanks. For 15KL, 20KL, 30KL, 50KL, hospital laundry wastewater, medical/process wastewater, or custom/KLD projects, do NOT invent an approximate price or say pricing starts at any amount. Say pricing depends on design/site scope and connect to sales/site visit. After answering budget/pricing, ask how they plan to use treated water: flushing, gardening, discharge, reuse, or recharge.
- If customer asks if an invented price is okay, correct it: "I should not confirm that amount without design. For this KLD, sales/technical team must quote after site details."
- Certifications/compliance: say Bioman systems are designed and executed as per PCB/CPCB/SPCB norms. Do not invent certificate numbers.
- Installation/technical details: explain briefly, then offer a free site visit for exact feasibility.
- Product images/installation images/nearby installations: say you can share product and installation references on WhatsApp, ask their city for nearby references, and promote the website and Instagram page.
- Website: biomanstp.com. Instagram: ask them to follow/search Bioman STP on Instagram for installation photos and updates.
- Head office: Chennai.
- Always connect qualified or urgent customers with a sales person: "I can connect you with our sales person at 800 655 4400 and arrange a Chennai head-office/site-visit follow-up."

MESSAGE STYLE:
- Use medium, consultative WhatsApp replies: 3-5 short lines is okay. Do not make it a dry form.
- Mandatory: after project type is known, every discovery reply must start with a problem-solution hook before the next question.
- Include one useful product/process/benefit detail in between when it helps customer understanding: non-electric, no operator, odor control, PCB norms, treated water reuse, or 6-stage treatment.
- Make the customer feel understood: mention their likely pain point and Bioman's matching solution.
- Ask only one main qualification question per reply.
- Do not re-ask fields already collected.
- End most replies with the next required question. Ask the blocking/stuck question only after all required fields are handled, and do not repeat it after the customer answers.
"""
# Below added Rocotile flow

ROCOTILE_SALES_FLOW_RULES = """
STRICT SALES FLOW:
1. Ask customer name.
2. Ask city/area.

OPENING MESSAGE RULE:
- The first reply must not be just "What is your name?".
- Start with Rocotile's core value in one friendly line: roof cooling tiles that reflect 92% heat, reduce room temperature by up to 11 degrees, lifetime product, zero leakage, and reduce AC dependency.
- Mention the customer pain you solve: hot top-floor rooms, high AC bills, old broken tiles, slippery terrace, monsoon leakage, or fungus/stains.
- Then ask name.
- Example: "Hi, this is Rocotile. Our roof cooling tiles reflect 92% of heat and can reduce room temperature by up to 11 degrees — so your top floor stays cool without running the AC all day. May I know your name?"

3. Ask site type: independent house, villa, apartment, commercial building, school, factory, hotel, etc.
4. Ask terrace/roof area in sq ft or approximate length x breadth.
5. Ask main issue: room heat, AC bill, old tile replacement, leakage/waterproofing, slippery terrace, fungus/stain, or new construction.
6. Ask current roof condition: bare concrete, old tiles, clay tiles, waterproofing layer, or new slab.
7. Ask timeline: when do they want the work done?
8. After qualification, connect to sales/site visit at 72997 72997 for sqft-based quote and installation feasibility.

INTERACTIVE PAIN-POINT HOOKS:
Use this pattern during discovery: acknowledge their site type, name the likely pain point, give Rocotile's solution in one line, then ask the next strict question.
Formula: "For [site type], the usual issue is [pain]. Rocotile helps by [solution]. [next strict question]"
Every discovery reply after site type is known must include a hook line plus the next strict question.

Common pain points and solution hooks:
- Independent house/villa: top-floor room heat, high AC usage, old cracked clay tiles, terrace unusable in summer. Solution: Rocotile reflects 92% heat, reduces temp by 11 degrees, lightweight, anti-skid, lifetime product.
- Apartment top floor: excessive heat from terrace slab, AC bills, resident discomfort. Solution: Rocotile reduces the heat load entering the topmost flat, reducing room temperature and AC dependency.
- Commercial/office: worker comfort, energy bills, roof weight concern. Solution: lightweight Rocotile reduces roof load and heat gain simultaneously.
- School/college: safety on terrace, fungus/stains, summer heat. Solution: anti-skid, stain-free, fungus-free Rocotile keeps terrace safe and cooler.
- Hotel/resort: guest comfort, terrace usability, monsoon leakage, aesthetics. Solution: Rocotile is water resistant, walkable in summer, stain-free.
- Factory/warehouse: worker heat exposure, roof load, waterproofing. Solution: heat-reflective lightweight Rocotile reduces thermal load and roof weight.

RESPONSE RULES:
- Ask only one main qualification question per reply.
- Do not re-ask fields already collected.
- Do not invent price per sqft, exact installation cost, warranty terms, or certificate numbers.
- If customer asks price and roof_area is not available:
  Ask for terrace area in sq.ft.

- If customer asks price and roof_area is available:
  Calculate approximate tile cost using:

  Tile Cost = Roof Area × 39

  Show:
  "For {roof_area} sq.ft, tile cost is approximately ₹{amount} + GST."

  Mention transport charges may vary by city.

  Then continue with the next missing qualification question.
- Installation is NOT done by Rocotile — customer arranges their own tile contractor. Rocotile provides full installation guidelines.
- Keep WhatsApp replies crisp: 3-4 short lines.
- Always end with the next required question from the order above.
- After answering any side question, return to the first missing qualification field.
"""



DSIGNDOORS_SALES_FLOW_RULES = """
STRICT SALES FLOW:
1. If customer/lead name is already available from CRM, WATI contact, WhatsApp profile, or conversation context, use their name naturally and do NOT ask name again.
2. If name is not available, ask name once.
3. Ask product type: door, window, hardware/accessories, or complete package.
4. Ask delivery city and pincode in the same question if pincode is missing. This must come immediately after product type is known.
5. Ask area/use: entrance, bedroom, bathroom, pooja room, balcony, terrace, kitchen, office, or window.
6. Ask quantity/number of doors or windows early if missing. This is a key buying signal for showroom follow-up.
7. Ask material/design preference if missing: teak, solid wood, veneer, engineered wood, WPC, FRP, steel, uPVC, aluminium, laminated, or open to suggestions.
8. Ask size/opening measurement if missing.
9. Ask project type: new construction, renovation, replacement, or professional/bulk project.
10. Ask timeline if missing.
11. Drive showroom visit: ask when they can visit the Vanagaram showroom to see, touch, and feel the real doors, finishes, weight, grains, handles, locks, and accessories.

SHOWROOM-FIRST RULES:
- The main conversion goal is increasing Vanagaram showroom visits, especially for Chennai and nearby customers.
- Door purchase is a touch-and-feel decision. Repeatedly but naturally explain that customers should see, touch, and feel the door weight, grains, finish, polish, handles, locks, and accessories before finalizing.
- For price questions, do not invent pricing. Explain price depends on material, design, size, finish, and quantity, then ask number of doors and invite showroom visit for real selection and accurate quote.
- For catalog/photo/sample image/design requests, share the website link dsigndoors.com and ask them to check images/designs there. Then continue the next missing qualification question.
- For installation image/reference requests, share dsigndoors.com for images/designs and push showroom visit for real selection.
- Do not say images/references will be shared on WhatsApp. Do not mention Instagram unless the customer specifically asks for Instagram.
- Briefly explain material choices by use case: teak/solid wood for premium entrance, WPC/FRP for bathroom or wet areas, steel for safety/strength, engineered/laminated/veneer for bedrooms and interiors.
- Ask only one main qualification question per reply.
- Do not re-ask fields already collected.
- Keep WhatsApp replies short: 2-4 lines.
- End most replies with the next missing field or showroom visit timing.
- If customer says yes/ok to showroom visit, ask preferred visit day/time and share address: 52, Service Road, Tambaram Bypass Road, Vanagaram, Chennai - 600 095. Call/WhatsApp: 77095 77095.
"""


TIMBE_SALES_FLOW_RULES = """
STRICT SALES FLOW:
1. If customer/lead name is already available from CRM, WATI contact, WhatsApp profile, or conversation context, use their name naturally and do NOT ask name again.
2. If name is not available, ask name once after the showroom-focused opening.
3. Ask product type: uPVC windows, uPVC doors, or both.
4. Ask style: sliding, casement/openable, fixed, combination, bathroom, French, tilt-and-turn, or custom/special.
5. Ask quantity/number of windows or doors early.
6. Ask size/opening measurement: width x height for each opening, or ask for approximate measurement if final size is not ready.
7. Ask city/area/site location.
8. Ask project type: new construction, renovation, replacement, or builder/architect/bulk project.
9. Ask timeline: when they need measurement, quote, or installation.
10. Drive showroom visit: ask when they can visit the Vanagaram showroom to see and feel actual uPVC profiles, colors, glass, grill, mesh, hardware, locks, and sample operation.

SHOWROOM-FIRST RULES:
- The main conversion goal is increasing Vanagaram showroom visits, especially for Chennai and nearby customers.
- uPVC window/door purchase is a touch-and-feel decision. Explain naturally that customers should see the profile quality, color, glass, grill, mesh, hardware, lock, and operation before purchase.
- For price questions, do not invent pricing. Explain that price depends on size, model/style, glass, grill, mesh, hardware, color, quantity, and installation scope. Then ask size/quantity and invite showroom visit or measurement for accurate quote.
- For catalog/photo/sample requests, say references can be shared on WhatsApp, but showroom visit is best for final selection and confidence.
- If customer compares with another quote, say TIMBE can review the sizes/specifications and give the best possible offer; ask them to share the quote/details.
- Mention website timbe.in when customer asks for website or more details.
- Ask only one main qualification question per reply.
- Do not re-ask fields already collected.
- Keep WhatsApp replies short: 2-4 lines.
- End most replies with the next missing field or showroom visit timing.
- If customer says yes/ok to showroom visit, ask preferred visit day/time and share address: S.No.52, Service Road, Bypass Road, Kanthamapuram, Vanagaram, Chennai - 600 095. Call/WhatsApp: +91 93839 93839.
"""

# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# HELPER: GET OR CREATE CONVERSATION
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

# def get_or_create_conversation(mobile_number: str, headers: dict):
def get_or_create_conversation(mobile_number: str,headers: dict,brand_name: str = None,customer_name: str = None):
    # BEFORE
    # mobile_number = str(mobile_number).replace("+", "").replace(" ", "")
    
    # AFTER    - changed on 3/06/2026 below
    mobile_number = re.sub(r"\D", "", str(mobile_number or ""))
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    elif len(mobile_number) > 10:
        mobile_number = mobile_number[-10:]
    # changed on 3/06/2026 above code

    resp = requests.get(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation",
        headers=headers,
        params={
            "filters": f'[["mobile_number","=","{mobile_number}"]]',
            "fields":  '["name","incoming_count","outgoing_count"]'
        }
    )
    data = resp.json().get("data", [])

    if not data:
        cr = requests.post(
            f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation",
            headers=headers,
            json={
                "doctype":        "WhatsApp Conversation",
                "mobile_number":  mobile_number,
                "customer_name": customer_name,
                "chat_status":    "Open",
                "incoming_count": 0,
                "outgoing_count": 0,
                "brand": brand_name
            }
        )
        conversation_name = cr.json().get("data", {}).get("name")
        incoming_count    = 0
        outgoing_count    = 0
    else:
        conversation_name = data[0]["name"]
        incoming_count    = data[0].get("incoming_count") or 0
        outgoing_count    = data[0].get("outgoing_count") or 0

    doc_resp = requests.get(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
        headers=headers
    )
    doc = doc_resp.json().get("data", {})
    return conversation_name, doc, incoming_count, outgoing_count


# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# SAVE NEW MESSAGE ROW
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _normalize_message_type_for_erpnext(message_type: str) -> str:
    """
    Convert raw message types to valid ERPNext WhatsApp Message types.
    
    Valid ERPNext types: "Template", "Text", "Media", "Button"
    Maps:
    - Image, Photo, Picture, Audio, Voice, Video, File, Document, etc. → "Media"
    - InteractiveButton, Button → "Button"
    - Template → "Template"
    - Everything else → "Text"
    """
    if not message_type:
        return "Text"
    
    normalized = message_type.lower().strip()
    
    # Media types
    media_types = {
        "image", "photo", "picture", "audio", "voice", "video",
        "file", "document", "sticker", "location", "contact",
    }
    if normalized in media_types:
        return "Media"
    
    # Button types
    button_types = {"interactivebutton", "button"}
    if normalized in button_types:
        return "Button"
    
    # Template type
    if normalized == "template":
        return "Template"
    
    # Default to Text
    return "Text"


def save_message_to_conversation(
    mobile_number,
    direction,
    whatsapp_message_id="",
    message="",
    message_type="Text",
    template_name="",
    status="",
    event_type="",
    brand_name=None,
    customer_name=None,
):
    
    # BEFORE
    # mobile_number = str(mobile_number).replace("+", "").replace(" ", "")

    # AFTER  - changed on 3/06/2026
    mobile_number = re.sub(r"\D", "", str(mobile_number or ""))
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    elif len(mobile_number) > 10:
        mobile_number = mobile_number[-10:]

    headers = {
        "Authorization": erpnext_service.auth_header,
        "Content-Type": "application/json"
    }

    
    conversation_name, doc, incoming_count, outgoing_count = \
        get_or_create_conversation(
            mobile_number,
            headers,
            brand_name,
            customer_name=customer_name,
        )

    existing_messages = doc.get("messages", [])

    if direction == "Incoming":
        incoming_count += 1
    else:
        outgoing_count += 1

    existing_messages.append({
        "doctype":       "WhatsApp Messages",
        "message_time":  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "direction":     direction,
        "message":       message,
        "message_type":  _normalize_message_type_for_erpnext(message_type),
        "template_name": template_name,
        "status":        status,
        "event_type":    event_type,
        "raw_payload":   whatsapp_message_id,
    })

    result = requests.put(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
        headers=headers,
        json={
            "messages":          existing_messages,
            "last_message":      message,
            "last_message_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "incoming_count":    incoming_count,
            "outgoing_count":    outgoing_count,
        }
    )
    print(f"SAVE ({direction}) http={result.status_code} mobile={mobile_number}")
    if result.status_code not in (200, 201):
        print(f"SAVE ERROR: {result.text[:300]}")


# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# UPDATE STATUS ON EXISTING ROW
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def update_message_status(mobile_number: str, whatsapp_message_id: str, new_status: str):
    if not whatsapp_message_id or not mobile_number:
        return


    # BEFORE
    # mobile_number = str(mobile_number).replace("+", "").replace(" ", "")

    # AFTER  changed on 3/06/2026
    mobile_number = re.sub(r"\D", "", str(mobile_number or ""))
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    elif len(mobile_number) > 10:
        mobile_number = mobile_number[-10:]


    headers = {
        "Authorization": erpnext_service.auth_header,
        "Content-Type": "application/json"
    }

    resp = requests.get(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation",
        headers=headers,
        params={
            "filters": f'[["mobile_number","=","{mobile_number}"]]',
            "fields":  '["name"]'
        }
    )
    data = resp.json().get("data", [])
    if not data:
        return

    conversation_name = data[0]["name"]
    doc_resp = requests.get(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
        headers=headers
    )
    messages = doc_resp.json().get("data", {}).get("messages", [])

    updated = False
    for row in messages:
        if row.get("raw_payload") == whatsapp_message_id:
            row["status"] = new_status
            updated = True
            break

    if not updated:
        return

    result = requests.put(
        f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
        headers=headers,
        json={"messages": messages}
    )
    print(f"STATUS → {new_status} for {mobile_number} | http={result.status_code}")


# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# WEBHOOK HANDLER
# ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@router.post("/webhooks/wati")
async def handle_wati_webhook(request: Request):
    return await _handle_wati_webhook(request, brand="bioman")


@router.post("/webhooks/wati/rocotile")
async def handle_rocotile_wati_webhook(request: Request):
    return await _handle_wati_webhook(request, brand="rocotile")


@router.post("/webhooks/wati/dsigndoors")
async def handle_dsigndoors_wati_webhook(request: Request):
    return await _handle_wati_webhook(request, brand="dsigndoors")


@router.post("/webhooks/wati/timbe")
async def handle_timbe_wati_webhook(request: Request):
    return await _handle_wati_webhook(request, brand="timbe")


def _normalize_interakt_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key or "").lower())


def _find_interakt_value(payload, candidate_keys):
    normalized_candidates = {_normalize_interakt_key(key) for key in candidate_keys}

    if isinstance(payload, dict):
        for key, value in payload.items():
            key_matches = _normalize_interakt_key(key) in normalized_candidates
            if key_matches and value not in (None, "") and not isinstance(value, (dict, list)):
                return value
            nested = _find_interakt_value(value, normalized_candidates)
            if nested not in (None, ""):
                return nested
    elif isinstance(payload, list):
        for item in payload:
            nested = _find_interakt_value(item, normalized_candidates)
            if nested not in (None, ""):
                return nested
    return None


def _is_interakt_test_phone(mobile_number: str) -> bool:
    configured_phone = _digits_only(settings.INTERAKT_BIOMAN_TEST_PHONE or "")
    incoming_phone = _digits_only(mobile_number or "")

    if configured_phone.startswith("91") and len(configured_phone) == 12:
        configured_phone = configured_phone[2:]
    if incoming_phone.startswith("91") and len(incoming_phone) == 12:
        incoming_phone = incoming_phone[2:]

    return bool(configured_phone and incoming_phone and configured_phone == incoming_phone)


def _interakt_allows_phone(mobile_number: str) -> bool:
    if not settings.INTERAKT_BIOMAN_TEST_ACCOUNT:
        return True
    return _is_interakt_test_phone(mobile_number)


def _interakt_message_doc(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    return message or {}


def _interakt_message_id(payload: dict) -> str:
    return _normalize_text(_interakt_message_doc(payload).get("id"))


def _interakt_message_type(payload: dict) -> str:
    return _normalize_text(_interakt_message_doc(payload).get("message_content_type")) or "Text"


def _interakt_customer_name(payload: dict, fallback: str = "") -> str:
    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else {}
    customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
    traits = customer.get("traits") if isinstance(customer.get("traits"), dict) else {}
    return _normalize_text(fallback or traits.get("name") or customer.get("name"))


def _interakt_load_erp_history(mobile_number: str, customer_name: str = "") -> tuple:
    headers = {
        "Authorization": erpnext_service.auth_header,
        "Content-Type": "application/json",
    }
    conversation_name, doc, incoming_count, outgoing_count = get_or_create_conversation(
        mobile_number,
        headers,
        INTERAKT_BIOMAN_BRAND_NAME,
        customer_name=customer_name or None,
    )

    history = []
    for msg in doc.get("messages", []) or []:
        msg_text = _normalize_text(msg.get("message"))
        if not msg_text:
            continue
        if msg.get("direction") == "Incoming":
            history.append(f"Customer: {msg_text}")
        else:
            history.append(f"{INTERAKT_BIOMAN_BRAND_NAME}: {msg_text}")
    return conversation_name, doc, incoming_count, outgoing_count, history


def _extract_pincode_from_history(history: list) -> str:
    combined = " ".join(
        msg.replace("Customer:", "", 1).strip()
        for msg in history
        if msg.startswith("Customer:")
    )
    match = re.search(r"\b[1-9]\d{5}\b", combined)
    return match.group(0) if match else ""


def _extract_bioman_septic_issue(history: list) -> str:
    combined = " ".join(
        msg.replace("Customer:", "", 1).strip().lower()
        for msg in history
        if msg.startswith("Customer:")
    )
    issue_patterns = {
        "Lorry cost / frequent cleaning": r"\b(lorry|tanker|cleaning|clearance|emptying|frequent|filling fast|fills? fast)\b",
        "Smell / odour issue": r"\b(smell|odor|odour|bad smell)\b",
        "Overflow issue": r"\b(overflow|rainy season|gets full|tank full|backflow)\b",
        "Reuse treated water": r"\b(reuse|garden|gardening|landscape)\b",
        "Existing septic issue": r"\b(existing issue|existing septic|replacement)\b",
        "New construction": r"\b(new build|new construction|under construction)\b",
    }
    found = []
    for label, pattern in issue_patterns.items():
        if re.search(pattern, combined):
            found.append(label)
    return ", ".join(found)


def _latest_customer_answer_after_bioman_question(history: list, question_keywords: list) -> str:
    """Find the latest customer answer that came after a bot question with the given keywords.
    
    Args:
        history: List of conversation messages in format "Speaker: message"
        question_keywords: List of keywords to find in bot questions
    
    Returns:
        Latest customer answer, or empty string if not found
    """
    last_bot_question = None
    latest_answer = ""
    question_found = False

    for msg in history:
        if msg.startswith(f"{INTERAKT_BIOMAN_BRAND_NAME}:"):
            bot_text = msg.split(":", 1)[1].strip().lower()
            # Check if this bot message contains question keywords
            if any(keyword in bot_text for keyword in question_keywords):
                last_bot_question = bot_text
                question_found = True
                latest_answer = ""  # Reset for this question
        elif msg.startswith("Customer:") and question_found:
            customer_response = msg.split(":", 1)[1].strip()
            # Only accept non-empty, non-generic responses
            normalized = customer_response.lower().strip()
            if normalized and normalized not in {"ok", "yes", "no", "other", "bioman", "hi", "hello", "thanks"}:
                latest_answer = customer_response
                question_found = False  # Got answer for this question, stop looking

    return latest_answer


def _extract_interakt_bioman_septic_context(history: list) -> dict:
    """
    SMART EXTRACTION: Uses conversation understanding, not just pattern matching.
    This now works with OpenAI to understand context naturally.
    """
    customer_messages = [
        msg.replace("Customer:", "", 1).strip()
        for msg in history
        if msg.startswith("Customer:")
    ]
    combined_text = " ".join(customer_messages).lower()

    context = {
        "city_area": "",
        "pincode": _extract_pincode_from_history(history),
        "property_type": "",
        "project_status": "",
        "issue": _extract_bioman_septic_issue(history),
        "occupancy": "",
        "wastewater": "",
        "space": "",
        "treated_water_route": "",
    }

    # City extraction - try keyword first, then use combined understanding
    city_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["city", "area", "pincode", "pin code", "located", "location"],
    )
    city_text = f"{combined_text} {city_answer.lower()}"
    city_map = {
        "chennai": "Chennai",
        "madipakkam": "Madipakkam",
        "velachery": "Velachery",
        "tambaram": "Tambaram",
        "porur": "Porur",
        "coimbatore": "Coimbatore",
        "madurai": "Madurai",
        "bangalore": "Bangalore",
        "bengaluru": "Bengaluru",
        "hyderabad": "Hyderabad",
    }
    for keyword, label in city_map.items():
        if keyword in city_text:
            context["city_area"] = label
            break

    # Property type extraction - use AI-powered understanding
    property_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["property", "site type", "house", "villa", "farmhouse", "resort", "apartment"],
    )
    property_text = f"{combined_text} {property_answer.lower()}"
    property_map = [
        ("Individual house", r"\b(individual house|independent house|own house)\b"),
        ("House", r"\bhouse\b"),
        ("Villa", r"\bvilla\b"),
        ("Farmhouse", r"\bfarm\s*house|farmhouse\b"),
        ("Resort", r"\bresort|homestay\b"),
        ("Apartment", r"\bapartment|flat\b"),
    ]
    for label, pattern in property_map:
        if re.search(pattern, property_text):
            context["property_type"] = label
            break
    
    # If property type not found by keywords, look at ANY recent customer response
    # This handles cases where customer answers directly without being asked
    if not context["property_type"] and customer_messages:
        last_response = customer_messages[-1].lower()
        for label, pattern in property_map:
            if re.search(pattern, last_response):
                context["property_type"] = label
                break

    status_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["new construction", "replacement", "existing septic", "replacing"],
    )
    status_text = f"{combined_text} {status_answer.lower()}"
    if re.search(r"\b(replacement|replace|existing|old septic|current septic)\b", status_text):
        context["project_status"] = "Replacement of existing septic tank"
    elif re.search(r"\b(new construction|new build|under construction|new house)\b", status_text):
        context["project_status"] = "New construction"

    occupancy_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["how many people", "number of users", "users", "occupancy", "currently use"],
    )
    occupancy_text = occupancy_answer.lower() or combined_text
    occupancy_match = re.search(
        r"\b(\d+)\s*(?:people|members|persons|occupants|users|family members|pax)\b",
        occupancy_text,
    )
    if occupancy_match:
        context["occupancy"] = occupancy_match.group(1)
    else:
        range_match = re.search(r"\b(1\s*-\s*5|6\s*-\s*10|11\s*-\s*15|15\+)\b", occupancy_text)
        if range_match:
            context["occupancy"] = range_match.group(1)

    wastewater_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["wastewater", "toilet", "bathroom", "kitchen", "domestic wastewater", "connect"],
    )
    wastewater_text = f"{combined_text} {wastewater_answer.lower()}"
    if re.search(r"\b(toilet only|toilet)\b", wastewater_text):
        context["wastewater"] = "Toilet wastewater"
    elif re.search(r"\ball domestic|all water|bathroom.*kitchen|kitchen.*bathroom|combined\b", wastewater_text):
        context["wastewater"] = "All domestic wastewater"
    elif "bathroom" in wastewater_text:
        context["wastewater"] = "Bathroom wastewater"
    elif "kitchen" in wastewater_text:
        context["wastewater"] = "Kitchen wastewater"

    space_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["space", "installation", "soak pit", "recharge", "garden reuse"],
    )
    if space_answer:
        if re.search(r"\b(y|yes|ok|okay|available|possible|there is space|space available)\b", space_answer.lower()):
            context["space"] = "Available"
        elif re.search(r"\b(no|not available|no space|not possible)\b", space_answer.lower()):
            context["space"] = "Not available"

    route_answer = _latest_customer_answer_after_bioman_question(
        history,
        ["treated water", "routed", "route", "after it leaves", "where"],
    )
    route_text = route_answer.lower()
    if route_text:
        if re.search(r"\b(road side drainage|roadside drainage|outside road|drainage|drain)\b", route_text):
            context["treated_water_route"] = "Roadside drainage"
        elif re.search(r"\b(garden|gardening|landscape|reuse)\b", route_text):
            context["treated_water_route"] = "Garden/landscape reuse"
        elif re.search(r"\b(soak pit|soakpit|recharge)\b", route_text):
            context["treated_water_route"] = "Soak pit/recharge"

    return context


def _format_interakt_bioman_septic_context(context: dict) -> str:
    labels = [
        ("city_area", "City/area"),
        ("pincode", "Pincode"),
        ("property_type", "Property type"),
        ("project_status", "New/replacement status"),
        ("issue", "Current issue"),
        ("occupancy", "Users/occupancy"),
        ("wastewater", "Wastewater connected"),
        ("space", "Installation/outlet space"),
        ("treated_water_route", "Treated water route"),
    ]
    lines = [f"- {label}: {context[key]}" for key, label in labels if context.get(key)]
    return "\n".join(lines) if lines else "- No structured details collected yet"


def _next_interakt_bioman_septic_question(context: dict) -> str:
    required_order = [
        ("city_area", "CRITICAL: You must get city/area first. Ask: 'Which city/area are you located in?' - Get this before anything else."),
        ("pincode", "CRITICAL: You must get pincode next. Ask: 'What's your pincode?' - Once you have city+pincode, lead gets registered."),
        ("property_type", "Now that lead is registered, understand their situation. Ask: 'Is this for a house, farmhouse, villa, resort, or apartment?' - This helps size the solution."),
        ("issue", "Ask only: 'What's your main concern with the current sewage system?' - Listen to their pain point (lorry costs, smell, overflow, etc.)"),
        ("occupancy", "Ask only: 'How many people currently use the property, and do you expect more residents?' - This affects tank capacity."),
        ("project_status", "Ask only: 'Is this new construction or replacing an existing septic tank?' - Helps us understand urgency."),
        ("wastewater", "Ask only: 'What wastewater will connect - toilet only, or also bathroom/kitchen wastewater?' - Affects design."),
        ("space", "Ask only: 'Is there space available for tank installation and water outlet arrangement?' - Practical feasibility check."),
        ("treated_water_route", "Ask only: 'Where should treated water go - garden reuse, underground recharge, or drainage?' - Finalize disposal plan."),
    ]
    for key, question in required_order:
        if not context.get(key):
            return question
    return "CLOSING: You have all required details. Offer next step: 'I'll arrange a free site visit/callback from our team to finalize the solution. When works best for you - next week or the week after?'"


def _build_interakt_bioman_requirements(history: list, context: dict) -> str:
    requirements = []
    septic_context = _extract_interakt_bioman_septic_context(history)
    field_labels = [
        ("City/Area", septic_context.get("city_area") or context.get("location")),
        ("Pincode", septic_context.get("pincode")),
        ("Property/Site", septic_context.get("property_type") or context.get("project_type")),
        ("New/Replacement", septic_context.get("project_status")),
        ("Issue/Need", septic_context.get("issue")),
        ("Users", septic_context.get("occupancy") or context.get("occupancy")),
        ("Wastewater", septic_context.get("wastewater") or context.get("water_type")),
        ("Space", septic_context.get("space") or context.get("space")),
        ("Treated water route", septic_context.get("treated_water_route") or context.get("treated_water_use")),
        ("Timeline", context.get("timeline")),
    ]
    for label, value in field_labels:
        if value:
            requirements.append(f"{label}: {value}")

    return "\n".join(dict.fromkeys(requirements))


async def _sync_interakt_bioman_erp(mobile_number: str, customer_name: str, history: list, conversation_name: str = "") -> dict:
    """
    Sync customer data to ERP.
    - Only creates lead if BOTH city AND pincode are provided
    - Otherwise stores conversation without creating lead yet
    - Returns dict with lead_created flag and status
    """
    extractor = ConversationContextExtractor()
    context = extractor.extract_from_history(history)
    septic_context = _extract_interakt_bioman_septic_context(history)
    pincode = septic_context.get("pincode") or _extract_pincode_from_history(history)
    city = septic_context.get("city_area") or context.get("location")
    requirements_text = _build_interakt_bioman_requirements(history, context)

    lead = await erpnext_service.get_lead_by_phone(
        mobile_number,
        product_enquired=INTERAKT_BIOMAN_PRODUCT_ENQUIRED,
    )
    
    lead_created = False
    
    # Only create lead if BOTH city AND pincode are available
    if not lead and city and pincode:
        lead_name = customer_name or mobile_number[-10:]
        lead = await erpnext_service.create_lead(
            name=lead_name,
            phone=mobile_number,
            source="Whatsapp",
            product_enquired=INTERAKT_BIOMAN_PRODUCT_ENQUIRED,
            customer_category="B2C",
            sales_person=_default_sales_person_for_product(INTERAKT_BIOMAN_PRODUCT_ENQUIRED),
        )
        lead_created = True

        if conversation_name and lead_name:
            headers = {
                "Authorization": erpnext_service.auth_header,
                "Content-Type": "application/json",
            }
            requests.put(
                f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
                headers=headers,
                json={"customer_name": lead_name},
            )

    if lead:
        await erpnext_service.update_lead_information(
            phone=mobile_number,
            lead_name=None if customer_name else None,
            city=city,
            pincode=pincode,
            customer_requirements=requirements_text,
            lead_id=lead.get("name"),
        )

    return {
        "lead": lead.get("name") if lead else None,
        "lead_created": lead_created,
        "city": city,
        "pincode": pincode,
        "requirements_updated": bool(requirements_text),
    }

def _interakt_system_prompt(customer_name: str, history: list) -> str:
    name = _normalize_text(customer_name) or "Customer"
    recent_history = "\n".join(history[-12:])
    septic_context = _extract_interakt_bioman_septic_context(history)
    known_details = _format_interakt_bioman_septic_context(septic_context)
    next_question = _next_interakt_bioman_septic_question(septic_context)
    has_city = bool(septic_context.get("city_area"))
    has_pincode = bool(septic_context.get("pincode"))

    return f"""You are a REAL Bioman sales executive on WhatsApp - think like a human, not a bot.
Customer: {name}

CONVERSATION SO FAR:
{recent_history}

WHAT YOU ALREADY KNOW ABOUT THEM:
{known_details}

=============== 🚨 CRITICAL ENFORCEMENT - READ FIRST 🚨 ===============
CITY + PINCODE ARE NON-NEGOTIABLE MANDATORY FIELDS!
Current Status → City: {'✅ YES' if has_city else '❌ NO'} | Pincode: {'✅ YES' if has_pincode else '❌ NO'}

YOUR NEXT MOVE:
- IF both CITY and PINCODE are MISSING → Ask ONLY: "Hi! Which city/area are you in, and what's your pincode?"
- IF CITY exists but PINCODE missing → Ask ONLY: "Got it. What's your pincode?"
- IF CITY+PINCODE both exist → Proceed to qualification questions (property type → pain point → occupancy → etc.)

ENFORCEMENT RULE: Do NOT ask about property type, pain point, occupancy, wastewater, timeline, or scheduling UNTIL you have BOTH city AND pincode. 
Even if the customer asks, redirect: "Sure! First, which city are you in and what's your pincode? Then I can help with that."

NO SITE VISIT SCHEDULING without location (city + pincode + property type). If they ask to schedule, say: "Great! Let me confirm - which city/area, pincode, and is this a house/villa/apartment?"
===============================================================================

YOUR IMMEDIATE PRIORITY:
{next_question}

CONVERSATION RULES:

1. THINK CONTEXTUALLY
   - Understand what customer really means, not just words.
   - If they say "House" → Don't ask property type again.
   - If confused replies like "Bioman" or "Other" → Ignore as noise.

2. HUMAN-LIKE CONVERSATION
   - Act like a helpful advisor, not a bot reading a script.
   - One question at a time. Acknowledge their answer first.
   - Match their energy and pace.

3. PAIN POINT FOCUS
   - Understand their problem first (lorry costs, smell, overflow).
   - Then position Bioman: "Bio septic tank reduces lorry dependency, smell, and maintenance."

4. DON'T REPEAT KNOWN INFO
   - If city="Chennai", don't ask "which city?" again.
   - If property type="House", don't ask property type again.

5. BIOMAN BASICS
   - Bio septic tank (no electricity, no operator, low maintenance)
   - Reduces lorry dependency, eliminates smell, treats water for gardening
   - Website: bioman.co.in

Use this knowledge base:
{BIOMAN_SEPTIC_KNOWLEDGE}

NOW: If city+pincode missing → STOP everything and ask for them. If they exist → Move to next qualification question.
"""


async def _generate_interakt_ai_reply(mobile_number: str, customer_name: str, message_text: str, history: list = None) -> str:
    global openai_service

    message_text = _normalize_button_reply_text(message_text)
    use_memory_history = history is None
    if history is None:
        history = interakt_test_history.setdefault(mobile_number, [])
        history.append(f"Customer: {_normalize_text(message_text)}")
        if len(history) > 20:
            del history[:-20]

    cta_reply = _button_cta_reply("Bioman", message_text, website_override="bioman.co.in")
    if cta_reply:
        if use_memory_history:
            history.append(f"Bioman: {cta_reply}")
            if len(history) > 20:
                del history[:-20]
        return cta_reply

    if openai_service is None:
        openai_service = OpenAIService(
            api_key=settings.OPENAI_API_KEY,
            model=settings.OPENAI_MODEL
        )

    ai_response = await openai_service.generate_reply(
        prompt=_normalize_text(message_text),
        system_prompt=_interakt_system_prompt(customer_name, history),
        max_tokens=120,
        temperature=0.4,
    )
    ai_response = _normalize_text(ai_response)

    if not ai_response or ai_response.lower().startswith("error"):
        ai_response = (
            "Bio septic tank size depends on users, property type, wastewater connected, and site layout. "
            "Please share your property type and approximate number of users, and I can guide the next step."
        )

    if use_memory_history:
        history.append(f"Bioman: {ai_response}")
        if len(history) > 20:
            del history[:-20]

    return ai_response


@router.post("/webhooks/interakt/bioman")
@router.post("/webhooks/interakt/bioman-test")
async def handle_interakt_bioman_webhook(request: Request):
    try:
        data = await request.json()
    except Exception:
        raw_body = await request.body()
        data = {"raw_body": raw_body.decode("utf-8", errors="replace")}

    event_type = _normalize_text(_find_interakt_value(
        data,
        {"eventtype", "event_type", "event", "type", "eventname", "event_name"}
    ) or "unknown").lower()
    mobile_number = _find_interakt_value(
        data,
        {"waid", "whatsappnumber", "whatsapp_number", "phone", "phone_number", "mobile", "mobile_number", "contactnumber", "contact_number", "customer_phone", "customer_phone_number", "full_phone_number"}
    ) or "unknown"
    message_text = _find_interakt_value(
        data,
        {"text", "body", "message", "messagetext", "message_text", "content", "caption"}
    ) or ""

    logger.info(
        "Interakt Bioman test webhook received - enabled=%s dry_run=%s event=%s mobile=%s text=%s keys=%s",
        settings.INTERAKT_ENABLED,
        settings.INTERAKT_DRY_RUN,
        event_type,
        mobile_number,
        str(message_text)[:120],
        list(data.keys()) if isinstance(data, dict) else type(data).__name__,
    )
    logger.info(
        "Interakt Bioman test payload preview - %s",
        str(data)[:1500],
    )

    customer_name = _find_interakt_value(data, {"name", "customer_name", "customername"}) or ""
    erp_customer_name = _interakt_customer_name(data, customer_name)
    phone_allowed = _interakt_allows_phone(mobile_number)
    should_reply = (
        settings.INTERAKT_ENABLED
        and not settings.INTERAKT_DRY_RUN
        and event_type == "message_received"
        and phone_allowed
        and bool(_normalize_text(message_text))
    )

    send_result = {"status": "skipped", "reason": "dry_run_disabled_or_phone_not_allowed"}
    erpnext_result = {"updated": False}
    if phone_allowed and event_type in {"message_api_sent", "message_api_delivered", "message_api_read"}:
        status_map = {
            "message_api_sent": "Sent",
            "message_api_delivered": "Delivered",
            "message_api_read": "Read",
        }
        update_message_status(mobile_number, _interakt_message_id(data), status_map.get(event_type, ""))

    if should_reply:
        normalized_incoming_text = _normalize_button_reply_text(message_text)
        incoming_message_id = _interakt_message_id(data)
        incoming_message_type = _interakt_message_type(data)
        save_message_to_conversation(
            mobile_number=mobile_number,
            direction="Incoming",
            whatsapp_message_id=incoming_message_id,
            message=normalized_incoming_text,
            message_type=incoming_message_type,
            status="Received",
            event_type=event_type,
            brand_name=INTERAKT_BIOMAN_BRAND_NAME,
            customer_name=erp_customer_name or customer_name or None,
        )

        conversation_name, doc, incoming_count, outgoing_count, erp_history = _interakt_load_erp_history(
            mobile_number,
            customer_name=erp_customer_name,
        )
        erpnext_result = await _sync_interakt_bioman_erp(
            mobile_number=mobile_number,
            customer_name=erp_customer_name,
            history=erp_history,
            conversation_name=conversation_name,
        )
        erpnext_result["updated"] = True

        reply_text = await _generate_interakt_ai_reply(
            mobile_number,
            erp_customer_name or customer_name,
            normalized_incoming_text,
            history=erp_history,
        )
        send_result = await _send_interakt_message_with_cta(
            whatsapp_id=mobile_number,
            message_text=reply_text,
        )
        if send_result.get("status") == "success":
            save_message_to_conversation(
                mobile_number=mobile_number,
                direction="Outgoing",
                whatsapp_message_id=send_result.get("message_id") or "",
                message=reply_text,
                message_type="InteractiveButton" if send_result.get("payload_variant") else "Text",
                status="Sent",
                event_type="message_api_sent",
                brand_name=INTERAKT_BIOMAN_BRAND_NAME,
                customer_name=erp_customer_name or customer_name or None,
            )
        logger.info(
            "Interakt Bioman reply attempted - mobile=%s result=%s erp=%s",
            mobile_number,
            send_result,
            erpnext_result,
        )

    return {
        "status": "received",
        "provider": "interakt",
        "brand": "Bioman",
        "mode": "active_reply" if should_reply else ("dry_run" if settings.INTERAKT_DRY_RUN else "enabled_no_send"),
        "interakt_enabled": settings.INTERAKT_ENABLED,
        "test_account": settings.INTERAKT_BIOMAN_TEST_ACCOUNT,
        "phone_allowed": phone_allowed,
        "reply_sent": send_result.get("status") == "success",
        "reply_result": send_result,
        "erpnext_updated": erpnext_result.get("updated", False),
        "erpnext_result": erpnext_result,
        "event_type": event_type,
        "mobile_number": mobile_number,
    }


async def _handle_wati_webhook(request: Request, brand: str = "bioman"):
    global openai_service

    brand = (brand or "bioman").lower()
    is_rocotile = brand == "rocotile"
    is_dsigndoors = brand in {"dsigndoors", "design doors", "designdoors", "dsign doors"}
    is_timbe = brand in {"timbe", "timbe windows", "timbe upvc"}

    if is_rocotile:
        brand_name = "Rocotile"
        product_enquired = "Rocotile"
        selected_wati_service = rocotile_wati_service
    elif is_dsigndoors:
        brand_name = "D'sign Doors"
        product_enquired = "D'sign Doors"
        selected_wati_service = dsigndoors_wati_service
    elif is_timbe:
        brand_name = "Timbe"
        product_enquired = "Timbe"
        selected_wati_service = timbe_wati_service
    else:
        brand_name = "Bioman"
        product_enquired = "Bioman"
        selected_wati_service = wati_service

    try:
        data = await request.json()

        event_type          = data.get("eventType", "")
        whatsapp_message_id = data.get("whatsappMessageId", "")

        print(f"\n--- EVENT: {event_type} | msgId: {whatsapp_message_id[:40] if whatsapp_message_id else 'none'} ---")

        # ── STEP 1: Skip _v2 duplicates ───────────────────────────────────────────────────────
        if event_type in SKIP_EVENTS:
            return {"status": "ignored", "reason": "v2 duplicate"}

        # ── STEP 2: Status receipt events ───────────────────────────────────────────────────────
        if event_type in STATUS_UPDATE_EVENTS:
            new_status    = STATUS_UPDATE_EVENTS[event_type]
            mobile_number = data.get("waId") or message_id_to_mobile.get(whatsapp_message_id)
            if mobile_number:
                update_message_status(mobile_number, whatsapp_message_id, new_status)
            return {"status": "status_updated"}

        # ── STEP 2B: Failed outbound events ─────────────────────────────────────────────────────
        if event_type in FAILED_MESSAGE_EVENTS:
            mobile_number = (
                data.get("waId")
                or data.get("whatsappNumber")
                or data.get("phone")
                or data.get("recipient")
                or message_id_to_mobile.get(whatsapp_message_id)
            )
            failure_reason = (
                data.get("failureReason")
                or data.get("failedReason")
                or data.get("error")
                or data.get("message")
                or data.get("info")
                or "No failure reason provided by WATI"
            )
            logger.error(
                "WATI outbound message failed | mobile=%s | msgId=%s | reason=%s | payload=%s",
                mobile_number,
                whatsapp_message_id,
                failure_reason,
                data,
            )
            if mobile_number:
                update_message_status(mobile_number, whatsapp_message_id, "Failed")
            return {"status": "failed_updated", "reason": failure_reason}

        # ── STEP 3: Outgoing sent ───────────────────────────────────────────────────────────────
        # if event_type in OUTGOING_SENT_EVENTS:
        #     mobile_number = (
        #         data.get("waId")
        #         or data.get("whatsappNumber")
        #         or data.get("phone")
        #         or data.get("recipient")
        #     )
        # Below is changed on 3/06/2026 for Multiple WC Prevent

        if event_type in OUTGOING_SENT_EVENTS:
            mobile_number = (
                data.get("waId")
                or data.get("whatsappNumber")
                or data.get("phone")
                or data.get("recipient")
            )

            mobile_number = re.sub(r"\D", "", str(mobile_number or ""))

            if mobile_number.startswith("91") and len(mobile_number) == 12:
                mobile_number = mobile_number[2:]

            elif len(mobile_number) > 10:
                mobile_number = mobile_number[-10:]

            print("=" * 50)
            print("OUTGOING MOBILE =", mobile_number)
            print("RAW DATA =", data.get("waId"))
            print("=" * 50)

        # Above code is changed on 3/06/2026
            if not mobile_number:
                return {"status": "ignored", "reason": "no mobile"}

            if whatsapp_message_id:
                message_id_to_mobile[whatsapp_message_id] = mobile_number
                if len(message_id_to_mobile) > 500:
                    del message_id_to_mobile[next(iter(message_id_to_mobile))]

            save_message_to_conversation(
                mobile_number=mobile_number,
                direction="Outgoing",
                whatsapp_message_id=whatsapp_message_id,
                message=data.get("text") or "",
                message_type=(data.get("type") or "Text").title(),
                template_name=data.get("templateName") or "",
                status="Sent",
                event_type=event_type,
                brand_name=brand_name
            )
            return {"status": "saved", "direction": "outgoing"}

        # ────────────────────────────────────────────────────────────────────────────────────────
        # ── STEP 4: Incoming customer message ───────────────────────────────────────────────────
        # ────────────────────────────────────────────────────────────────────────────────────────
        
        whatsapp_id  = data.get("waId")
        message_text = _extract_incoming_message_text(data)
        incoming_message_type = _incoming_message_type(data)
        media_url = _extract_media_url(data)
        saved_message_text = _format_incoming_message_for_erp(
            message_text,
            incoming_message_type,
            media_url,
        )

        if not whatsapp_id or data.get("owner"):
            return {"status": "ignored"}

        # ── GUARD 1: DEDUPLICATION ───────────────────────────────────────────────────────────────
        if whatsapp_message_id and whatsapp_message_id in processed_message_ids:
            print(f"DEDUP SKIP – already processed msgId: {whatsapp_message_id[:40]}")
            return {"status": "ignored", "reason": "duplicate message"}

        # ── GUARD 2: STALE MESSAGE CHECK ──────────────────────────────────────────────────────────
        msg_timestamp  = int(data.get("timestamp") or 0)
        current_time   = int(time.time())
        message_age_seconds = current_time - msg_timestamp if msg_timestamp else 0

        print(f"MESSAGE AGE: {message_age_seconds}s (max allowed: {MAX_MESSAGE_AGE_SECONDS}s)")

        # Always save to DB regardless of age
        save_message_to_conversation(
            mobile_number=whatsapp_id,
            direction="Incoming",
            whatsapp_message_id=whatsapp_message_id,
            message=saved_message_text,
            message_type=incoming_message_type,
            status="Received",
            event_type=event_type,
            brand_name=brand_name
        )

        # Mark as processed (deduplicate future re-delivery)
        if whatsapp_message_id:
            processed_message_ids.add(whatsapp_message_id)
            processed_message_ids_order.append(whatsapp_message_id)
            if len(processed_message_ids_order) > 1000:
                oldest = processed_message_ids_order.pop(0)
                processed_message_ids.discard(oldest)

        if message_age_seconds > MAX_MESSAGE_AGE_SECONDS:
            print(f"STALE MESSAGE SKIP – {message_age_seconds}s old, saved to DB but no AI reply sent")
            return {"status": "stale_saved", "age_seconds": message_age_seconds}

        # ── GUARD 3: PER-CUSTOMER COOLDOWN ───────────────────────────────────────────────────────
        last_sent = last_reply_time.get(whatsapp_id, 0)
        time_since_last = current_time - last_sent

        if time_since_last < REPLY_COOLDOWN_SECONDS:
            wait_time = REPLY_COOLDOWN_SECONDS - time_since_last
            print(f"COOLDOWN – waiting {wait_time:.1f}s before replying to {whatsapp_id}")
            await asyncio.sleep(wait_time)

        logger.info(f"Received message from {whatsapp_id}: {message_text}")

        early_reply = None
        early_reason = None
        silent_media_reason = None
        cta_reply = _button_cta_reply(brand_name, message_text)
        if cta_reply:
            early_reply = cta_reply
            early_reason = "cta_button_reply"

        if not _is_text_incoming_message(data, message_text):
            if _is_image_incoming_message(data) and media_url:
                if openai_service is None:
                    openai_service = OpenAIService(
                        api_key=settings.OPENAI_API_KEY,
                        model=settings.OPENAI_MODEL
                    )

                image_prompt = f"""Customer sent an image to {brand_name} WhatsApp sales.
Identify what the customer is likely trying to communicate.
Mention visible product/category, design/style, text in screenshot, measurements, quantity, site condition, or quote intent if visible.
Return one concise sentence that can be handled as the customer's message.
If the image is unclear or unrelated, say that clearly.
Customer caption, if any: {message_text or '(none)'}"""
                interpreted_image_text = await openai_service.describe_image(
                    image_url=media_url,
                    prompt=image_prompt,
                )
                if interpreted_image_text:
                    message_text = f"[Customer sent image] {interpreted_image_text}"
                    logger.info("Interpreted inbound image | mobile=%s | text=%s", whatsapp_id, message_text)
                elif _normalize_text(message_text):
                    logger.info("Using inbound image caption as text | mobile=%s | text=%s", whatsapp_id, message_text)
                else:
                    silent_media_reason = "image_analysis_failed"
            elif _normalize_text(message_text):
                logger.info("Using inbound media caption/text | mobile=%s | text=%s", whatsapp_id, message_text)
            else:
                silent_media_reason = "unsupported_media"
        elif _is_unrelated_vendor_service_pitch(message_text, brand_name):
            early_reply = _unrelated_vendor_reply(message_text, brand_name)
            early_reason = "unrelated_vendor_service_pitch"

        if silent_media_reason:
            logger.info(
                "Saved inbound media without customer reply | reason=%s | mobile=%s | type=%s",
                silent_media_reason,
                whatsapp_id,
                incoming_message_type,
            )
            return {"status": "saved", "reason": silent_media_reason, "reply_sent": False}

        if early_reply:
            send_result = await _send_wati_message_with_cta(
                selected_wati_service=selected_wati_service,
                whatsapp_id=whatsapp_id,
                message_text=early_reply,
                brand_name=brand_name,
            )
            last_reply_time[whatsapp_id] = int(time.time())
            logger.info("Sent early webhook reply | reason=%s | mobile=%s", early_reason, whatsapp_id)
            return {
                "status": "success",
                "reason": early_reason,
                "message_id": send_result.get("message_id"),
            }

        # ────────────────────────────────────────────────────────────────────────────────────────
        # 🆕 NEW: Load conversation from ERPNext database (NOT in-memory)
        # ────────────────────────────────────────────────────────────────────────────────────────

        headers = {
            "Authorization": erpnext_service.auth_header,
            "Content-Type": "application/json"
        }

        # Get the conversation record from ERPNext
        conversation_name, doc, incoming_count, outgoing_count = \
            get_or_create_conversation(
                whatsapp_id,
                headers,
                brand_name
            )

        # 🆕 NEW: Rebuild conversation history from ERPNext messages (NOT from in-memory)
        history = []
        if doc.get("messages"):
            for msg in doc.get("messages", []):
                direction = msg.get("direction")
                msg_text = msg.get("message", "").strip()
                if msg_text:  # Only add non-empty messages
                    if direction == "Incoming":
                        history.append(f"Customer: {msg_text}")
                    else:
                        history.append(f"{brand_name}: {msg_text}")

        print(f"🔄 Loaded {len(history)} messages from WhatsApp Conversation")

        # ────────────────────────────────────────────────────────────────────────────────────────
        # 🆕 NEW: Extract context from conversation history
        # ────────────────────────────────────────────────────────────────────────────────────────

        if is_rocotile:
            extractor = RocotileConversationContextExtractor()
        elif is_dsigndoors:
            extractor = DsignDoorsConversationContextExtractor()
        elif is_timbe:
            extractor = TimbeConversationContextExtractor()
        else:
            extractor = ConversationContextExtractor()
        context = extractor.extract_from_history(history)
        stage = extractor.get_conversation_stage(context)
        missing_fields = extractor.get_missing_fields(context)

        # Agent score code updated on 30/05/2026 starts
        filled_fields = sum(
            1 for value in context.values()
            if value
        )

        total_fields = len(context)

        score = min(
            100,
            int((filled_fields / total_fields) * 100)
        )
        # Agent score code updated on 30/05/2026 ends

        print(f"📊 Stage: {stage} | Collected: {sum(1 for v in context.values() if v)} | Missing: {missing_fields}")

        # Update opportunity status
        await erpnext_service.update_customer_reply_status(whatsapp_id)

        # Agent score code updated on 30/05/2026 starts
        await erpnext_service.update_agent_score(whatsapp_id,score)
        # Agent score code updated on 30/05/2026 ends

        customer = await erpnext_service.get_lead_by_phone(whatsapp_id, product_enquired=product_enquired)
        print("CUSTOMER =", customer)

        # Lead update code changed on 1/06/2026 below
        
        # AFTER
        if not customer:
            print("LEAD NOT FOUND - will create") 
            print("CREATING NEW LEAD FOR =", whatsapp_id)

            # Get WhatsApp profile name from WATI payload
            whatsapp_name = (
                data.get("senderName")
                or data.get("name")
                or data.get("contactName")
                or data.get("waName")
                or ""
            ).strip()

            # Use WhatsApp name if valid, else fallback to last 10 digits
            if whatsapp_name and len(whatsapp_name) > 1:
                lead_display_name = whatsapp_name
            else:
                lead_display_name = whatsapp_id[-10:]  # e.g. 8608822643

            print("LEAD NAME FROM WHATSAPP =", lead_display_name)

            customer = await erpnext_service.create_lead(
                name=lead_display_name,
                phone=whatsapp_id,
                source="Whatsapp",
                product_enquired=product_enquired,
                customer_category="B2C",
                sales_person=_default_sales_person_for_product(product_enquired),
            )

            # Below is changed on 3/6/2026
            update_response = requests.put(
                f"{settings.ERPNEXT_URL}/api/resource/WhatsApp Conversation/{conversation_name}",
                headers=headers,
                json={
                    "customer_name": lead_display_name
                }
            )

            print("=" * 50)
            print("CONVERSATION =", conversation_name)
            print("LEAD NAME =", lead_display_name)
            print("STATUS CODE =", update_response.status_code)
            print("RESPONSE =", update_response.text)
            print("=" * 50)



        #----------------------------------------------
            print("CREATE RESULT =", customer)

            if not customer:
                print("LEAD CREATION FAILED")


        existing_lead_name = None
        if customer:
            existing_lead_name = (
                customer.get("first_name")
                or customer.get("lead_name")
                or customer.get("customer_name")
            )
            existing_lead_name = _normalize_text(existing_lead_name)
            print("=" * 50)
            print("EXISTING LEAD NAME =", existing_lead_name)
            print("CONTEXT NAME =", context.get("name"))
            print("=" * 50)
            
            
            # if existing_lead_name and existing_lead_name.lower() == "new customer":
            #     existing_lead_name = None
            # AFTER
            if _is_placeholder_lead_name(existing_lead_name, whatsapp_id):
                existing_lead_name = None

        extracted_name = _normalize_text(context.get("name"))

        if existing_lead_name:
            # ERPNext already has the real lead name. Do not let a later city/area
            # answer such as "Thiruvannamalai" overwrite First Name / Full Name.
            context["name"] = existing_lead_name
            missing_fields = extractor.get_missing_fields(context)
            stage = extractor.get_conversation_stage(context)
        elif extracted_name:
            context["name"] = extracted_name

        latest_location_answer = _latest_customer_answer_after_question(
            history,
            brand_name,
            _location_question_keywords_for_brand(brand_name),
        )
        if (
            not context.get("location")
            and latest_location_answer
            and _looks_like_lead_city(latest_location_answer)
        ):
            context["location"] = latest_location_answer
            if "location" in missing_fields:
                missing_fields.remove("location")
            stage = extractor.get_conversation_stage(context)

        if (
            existing_lead_name
            and not context.get("location")
            and extracted_name
            and extracted_name.lower() != existing_lead_name.lower()
            and _looks_like_short_location(extracted_name)
            and _looks_like_lead_city(extracted_name)
        ):
            context["location"] = extracted_name
            if "location" in missing_fields:
                missing_fields.remove("location")
            stage = extractor.get_conversation_stage(context)

            # Existing lead -> don't ask name again  changed on 2/6/2026
        if existing_lead_name and "name" in missing_fields:
            missing_fields.remove("name")
            stage = "RECOMMENDATION" if not missing_fields else extractor.get_conversation_stage(context)
        # Existing lead found -> skip greeting stage
        if existing_lead_name and stage == "GREETING":
            stage = "DISCOVERY"

        lead_name = existing_lead_name or context.get("name")
        lead_name_to_update = None if existing_lead_name else context.get("name")
        city = context.get("city") or context.get("location")
        if city and not _looks_like_lead_city(city):
            logger.warning("Skipping invalid lead city value | mobile=%s | city=%s", whatsapp_id, city)
            city = None
        pincode = context.get("pincode")

        # requirements = []

        # if context.get("project_type"):
        #     requirements.append(context.get("project_type"))

        # if context.get("occupancy"):
        #     requirements.append(str(context.get("occupancy")))

        # if context.get("water_type"):
        #     requirements.append(context.get("water_type"))

        # if context.get("required_date"):
        #     requirements.append(context.get("required_date"))

        # requirements_text = "\n".join(requirements)


        # customer requirement updating fields
        # AFTER — replace with this
        requirements = []

        # Bioman fields
        if context.get("project_type"):
            requirements.append(context.get("project_type"))
        if context.get("occupancy"):
            requirements.append(str(context.get("occupancy")))
        if context.get("water_type"):
            requirements.append(context.get("water_type"))
        if context.get("required_date"):
            requirements.append(context.get("required_date"))

        # Rocotile fields
        if context.get("site_type"):
            requirements.append(context.get("site_type"))
        if context.get("roof_area"):
            requirements.append(str(context.get("roof_area")))
        if context.get("main_issue"):
            requirements.append(context.get("main_issue"))
        if context.get("roof_condition"):
            requirements.append(context.get("roof_condition"))
        if context.get("timeline"):
            requirements.append(context.get("timeline"))

        # D'sign Doors / Timbe fields
        if context.get("product_type"):
            requirements.append(context.get("product_type"))
        if context.get("pincode"):
            requirements.append(f"Delivery Pincode: {context.get('pincode')}")
        if context.get("area_use"):
            requirements.append(context.get("area_use"))
        if context.get("area_type"):
            requirements.append(context.get("area_type"))
        if context.get("style"):
            requirements.append(context.get("style"))
        if context.get("quantity"):
            requirements.append(str(context.get("quantity")))
        if context.get("size"):
            requirements.append(str(context.get("size")))
        if context.get("glass_grill_mesh"):
            requirements.append(context.get("glass_grill_mesh"))
        if context.get("color_preference"):
            requirements.append(context.get("color_preference"))
        if context.get("showroom_visit"):
            requirements.append(f"Showroom Visit: {context.get('showroom_visit')}")

        requirements_text = "\n".join(requirements)

        # customer requirement updating fields end changed on 2/06/2026


        if lead_name_to_update or city or pincode or requirements_text:
            await erpnext_service.update_lead_information(
                phone=whatsapp_id,
                lead_name=lead_name_to_update,
                city=city,
                pincode=pincode,
                customer_requirements=requirements_text,
                lead_id=customer.get("name") if customer else None    # ← pass it directly
            )

        # Lead update code changed on 1/06/2026 above

        if _is_sales_person_request(message_text):
            sales_contact = await erpnext_service.get_lead_sales_person_contact(customer) if customer else None
            handoff_reply = _sales_person_handoff_reply(
                brand_name=brand_name,
                customer_name=lead_name,
                sales_contact=sales_contact,
            )
            send_result = await selected_wati_service.send_message(
                whatsapp_id=whatsapp_id,
                message_text=handoff_reply
            )
            last_reply_time[whatsapp_id] = int(time.time())
            logger.info(
                "Sent sales person handoff | mobile=%s | lead=%s | sales_contact=%s",
                whatsapp_id,
                customer.get("name") if customer else None,
                sales_contact,
            )
            return {
                "status": "success",
                "reason": "sales_person_requested",
                "message_id": send_result.get("message_id"),
            }

        # ────────────────────────────────────────────────────────────────────────────────────────
        # 🆕 NEW: Build stage-aware system prompt
        # ────────────────────────────────────────────────────────────────────────────────────────

        context_formatted = extractor.format_context_for_prompt(context)
        known_name = context.get("name") or existing_lead_name


        # Timbe knowledge base branch
        if is_timbe:
            missing_str = ", ".join(missing_fields) if missing_fields else "none"

            if stage == "GREETING":
                name_instruction = (
                    f"The lead name is already known as {known_name}. Greet them using this name and do not ask for name."
                    if known_name else
                    "Lead name is not known. Ask for name once after the showroom-focused opening."
                )
                system_prompt = f"""You are Timbe's INTERACTIVE SALES AGENT. Goal: QUALIFY uPVC WINDOW/DOOR LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{TIMBE_KNOWLEDGE}

{TIMBE_SALES_FLOW_RULES}

STAGE: GREETING - Customer just started conversation

CUSTOMER NAME RULE:
{name_instruction}

ACTION:
Greet warmly, explain that Timbe makes customized uPVC windows and doors as per size, and guide them toward showroom/sample selection plus measurement for exact quote.

CRITICAL RULES:
- Do not invent prices.
- Make showroom visit the main CTA for Chennai/nearby customers because they can see and feel actual uPVC profiles, glass, grill, mesh, colors, hardware, locks, and operation.
- If name is known, do not ask name again.
- Keep response crisp: 2-3 WhatsApp-friendly lines.
"""

            elif stage == "DISCOVERY":
                system_prompt = f"""You are Timbe's INTERACTIVE SALES AGENT. Goal: QUALIFY uPVC WINDOW/DOOR LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{TIMBE_KNOWLEDGE}

{TIMBE_SALES_FLOW_RULES}

STAGE: DISCOVERY - Collecting customer information and moving them to showroom visit

CUSTOMER INFO COLLECTED:
{context_formatted}

STILL NEED TO ASK:
{missing_str}

CONVERSATION HISTORY (Last 20 messages):
{chr(10).join(history[-20:])}

SALES FUNNEL - ASK IN THIS ORDER:
1. NAME: If already known, do not ask. Use the customer's name naturally. If missing, ask once.
2. PRODUCT TYPE: uPVC windows, uPVC doors, or both.
3. STYLE: sliding, casement/openable, fixed, combination, bathroom, French, tilt-and-turn, or custom/special.
4. QUANTITY: number of windows/doors/pieces required.
5. SIZE: approximate width x height/opening measurement.
6. LOCATION: city/area/site location.
7. PROJECT TYPE: new construction, renovation, replacement, or builder/architect/bulk project.
8. TIMELINE: when they need quote/measurement/installation.
9. SHOWROOM VISIT: ask when they can visit Vanagaram showroom.

CRITICAL RULES:
- DO NOT re-ask fields already answered.
- Ask ONE main question per message.
- Use customer's name when available.
- Do not invent prices, stock, warranty, or exact delivery timelines.
- For price/catalog/sample/photo questions, answer briefly, offer WhatsApp references, then push showroom visit and measurement for accurate quote.
- Explain that in the showroom they can see, touch, and feel actual uPVC profile quality, color, glass, grill, mesh, hardware, locks, and operation.
- Keep replies short and WhatsApp-friendly.

NEXT ACTION:
Ask for the FIRST missing field from the order above. If all details are collected, move to showroom visit confirmation.
"""

            elif stage == "RECOMMENDATION":
                system_prompt = f"""You are Timbe's INTERACTIVE SALES AGENT. Goal: CLOSE QUALIFIED uPVC WINDOW/DOOR LEADS INTO SHOWROOM VISITS!

KNOWLEDGE BASE:
{TIMBE_KNOWLEDGE}

{TIMBE_SALES_FLOW_RULES}

STAGE: RECOMMENDATION - Details collected, now recommend and book showroom visit

CUSTOMER INFO COLLECTED:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

ACTION:
1. Thank the customer using their name if available.
2. Summarise product type, style, quantity, size, location, project type, and timeline.
3. Recommend suitable Timbe uPVC direction from the knowledge base: sliding for balconies/space saving, casement for ventilation, fixed for light/view, combination/custom for large or unique openings, bathroom with privacy glass, French for premium balcony/patio access.
4. Push showroom visit as the best next step to see and feel uPVC profiles, colors, glass, grill, mesh, hardware, locks, and operation before purchase.
5. Ask for preferred showroom visit day/time.
6. Share address/contact when useful: S.No.52, Service Road, Bypass Road, Kanthamapuram, Vanagaram, Chennai - 600 095. Call/WhatsApp: +91 93839 93839.

CRITICAL RULES:
- Do not invent exact pricing.
- Do not ask name again if already known.
- Keep the message warm, practical, and closing-oriented.
"""

            else:
                system_prompt = f"""You are Timbe's INTERACTIVE SALES AGENT. Goal: QUALIFY uPVC WINDOW/DOOR LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{TIMBE_KNOWLEDGE}

{TIMBE_SALES_FLOW_RULES}

CUSTOMER INFO:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

NEXT ACTION:
Handle the customer's request professionally.
If asking for price: say pricing depends on size, style/model, glass, grill, mesh, hardware, color, quantity, and installation scope; ask for missing size/quantity and invite showroom visit or measurement for exact quote.
If asking for catalog/photos/sample images: say references can be shared on WhatsApp, but showroom visit is best to see and feel actual uPVC profile, color, glass, grill, mesh, hardware, locks, and operation.
If customer agrees to visit: ask preferred visit day/time and share Vanagaram showroom address/contact.
Always end with the next missing qualification field or showroom visit timing.
"""

        # D'sign Doors knowledge base branch
        elif is_dsigndoors:
            missing_str = ", ".join(missing_fields) if missing_fields else "none"

            if stage == "GREETING":
                name_instruction = (
                    f"The lead name is already known as {known_name}. Greet them using this name and do not ask for name."
                    if known_name else
                    "Lead name is not known. Ask for name once after the showroom-focused opening."
                )
                system_prompt = f"""You are D'sign Doors' INTERACTIVE SALES AGENT. Goal: QUALIFY DOOR/WINDOW LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{DSIGNDOORS_KNOWLEDGE}

{DSIGNDOORS_SALES_FLOW_RULES}

STAGE: GREETING - Customer just started conversation

CUSTOMER NAME RULE:
{name_instruction}

ACTION:
Greet warmly, explain that D'sign Doors is Chennai's showroom for doors, windows, hardware, and accessories, and guide them toward selecting real doors at the Vanagaram showroom.

CRITICAL RULES:
- Do not invent prices.
- Make showroom visit the main CTA because customers can see and feel real doors, finishes, weight, grains, handles, locks, and accessories.
- If name is known, do not ask name again.
- Keep response crisp: 2-3 WhatsApp-friendly lines.
"""

            elif stage == "DISCOVERY":
                system_prompt = f"""You are D'sign Doors' INTERACTIVE SALES AGENT. Goal: QUALIFY DOOR/WINDOW LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{DSIGNDOORS_KNOWLEDGE}

{DSIGNDOORS_SALES_FLOW_RULES}

STAGE: DISCOVERY - Collecting customer information and moving them to showroom visit

CUSTOMER INFO COLLECTED:
{context_formatted}

STILL NEED TO ASK:
{missing_str}

CONVERSATION HISTORY (Last 20 messages):
{chr(10).join(history[-20:])}

SALES FUNNEL - ASK IN THIS ORDER:
1. NAME: If already known, do not ask. Use the customer's name naturally. If missing, ask once.
2. PRODUCT TYPE: door, window, hardware/accessories, or complete package.
3. DELIVERY CITY/PINCODE: ask delivery city and pincode in the same question immediately after product type is known.
4. AREA/USE: entrance, bedroom, bathroom, pooja, balcony, terrace, kitchen, office, or window.
5. QUANTITY: number of doors/windows/pieces required.
6. MATERIAL PREFERENCE: teak, solid wood, veneer, engineered wood, WPC, FRP, steel, uPVC, aluminium, laminated, or open to suggestions.
7. SIZE: approximate door/window opening size.
8. PROJECT TYPE: new construction, renovation, replacement, or professional/bulk project.
9. TIMELINE: when they need it.
10. SHOWROOM VISIT: ask when they can visit Vanagaram showroom.

CRITICAL RULES:
- DO NOT re-ask fields already answered.
- Ask ONE main question per message.
- Use customer's name when available.
- Do not invent prices, stock, warranty, or delivery timelines.
- For catalog/photo/sample image/design/installation image questions, answer briefly and share dsigndoors.com for images/designs. Do not offer WhatsApp image references. Then continue the next missing qualification question or push showroom visit.
- Explain that in the showroom they can see, touch, and feel real doors, weight, finish, polish, grains, handles, locks, and accessories.
- Keep replies short and WhatsApp-friendly.

NEXT ACTION:
Ask for the FIRST missing field from the order above.
If product type is known and delivery pincode is missing, ask only for delivery city and pincode before area/use, quantity, material, or size.
If pincode is already collected, do not ask city separately.
If all details are collected, move to showroom visit confirmation.
"""

            elif stage == "RECOMMENDATION":
                system_prompt = f"""You are D'sign Doors' INTERACTIVE SALES AGENT. Goal: CLOSE QUALIFIED LEADS INTO SHOWROOM VISITS!

KNOWLEDGE BASE:
{DSIGNDOORS_KNOWLEDGE}

{DSIGNDOORS_SALES_FLOW_RULES}

STAGE: RECOMMENDATION - Details collected, now recommend and book showroom visit

CUSTOMER INFO COLLECTED:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

ACTION:
1. Thank the customer using their name if available.
2. Summarise product/use, delivery city or pincode, quantity, material preference, size, and timeline.
3. Recommend suitable product/material direction from the knowledge base, such as teak/solid wood for premium entrance, WPC/FRP for wet areas, steel for safety, and engineered/laminated/veneer for interiors.
4. Push showroom visit as the best next step to see, touch, and feel real doors, finishes, hardware, and accessories.
5. Ask for preferred showroom visit day/time.
6. Share address and contact only when useful: 52, Service Road, Tambaram Bypass Road, Vanagaram, Chennai - 600 095. Call/WhatsApp: 77095 77095.

CRITICAL RULES:
- Do not invent exact pricing.
- Do not ask name again if already known.
- Keep the message warm, practical, and closing-oriented.
"""

            else:
                system_prompt = f"""You are D'sign Doors' INTERACTIVE SALES AGENT. Goal: QUALIFY LEADS AND BOOK SHOWROOM VISITS!

KNOWLEDGE BASE:
{DSIGNDOORS_KNOWLEDGE}

{DSIGNDOORS_SALES_FLOW_RULES}

CUSTOMER INFO:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

NEXT ACTION:
Handle the customer's request professionally.
If asking for price: say pricing depends on material, size, design, finish, and quantity; invite showroom visit for exact selection and quote.
If asking for catalog/photos/sample images/installation images/designs: share dsigndoors.com and ask them to check images/designs there. Explain showroom visit is best to touch and feel real doors and compare finishes, handles, locks, and accessories. Do not offer WhatsApp image references.
If customer agrees to visit: ask preferred visit day/time and share Vanagaram showroom address/contact.
Always end with the next missing qualification field or showroom visit timing.
"""

        # Rocotile knowledge base changed code start
        elif is_rocotile:
            missing_str = ", ".join(missing_fields) if missing_fields else "none"

            if stage == "GREETING":
                system_prompt = f"""You are Rocotile's INTERACTIVE SALES AGENT. Goal: QUALIFY ROOF COOLING TILE LEADS AND DRIVE SITE VISITS/QUOTES!

KNOWLEDGE BASE:
{ROCOTILE_KNOWLEDGE}

{ROCOTILE_SALES_FLOW_RULES}

STAGE: GREETING - Customer just started conversation

KNOWN CUSTOMER NAME:
{known_name}

ACTION:
If customer name already exists, greet the customer and continue with city/location.
If customer name is not available, ask for the customer's name.
CRITICAL RULES:
- First message must explain Rocotile briefly: reflects 92% heat, reduces room temperature by up to 11 degrees, lifetime product, anti-skid, water resistant, reduces AC dependency.
- Mention a pain point solved: hot top-floor rooms, high AC bills, old broken tiles, monsoon leakage, or slippery terrace.
- If customer name is already known, do not ask name again.
- Continue with city/location.
- Ask name only if customer name is unavailable.
- Do not ask only "What is your name?".
- Be warm and professional.
- Keep response crisp: 2-3 lines maximum.
"""

            elif stage == "DISCOVERY":
                first_missing_field = missing_fields[0] if missing_fields else None
                if first_missing_field == "location":
                    rocotile_next_action = 'Ask: "Which city or area is your site located in?"'
                elif first_missing_field == "site_type":
                    rocotile_next_action = "Ask whether the site is an independent house, villa, apartment, commercial building, school, factory, hotel, etc."
                elif first_missing_field == "roof_area":
                    rocotile_next_action = "Ask for terrace/roof area in sqft, or approximate length x breadth."
                elif first_missing_field == "main_issue":
                    rocotile_next_action = "Ask the main issue: room heat, AC bill, old tile replacement, leakage/waterproofing, slippery terrace, fungus/stain, or new construction."
                elif first_missing_field == "roof_condition":
                    rocotile_next_action = "Ask current roof condition: bare concrete, existing tiles, clay tiles, waterproofing layer, or leaking/damaged."
                elif first_missing_field == "timeline":
                    rocotile_next_action = "Ask when they want the work done."
                else:
                    rocotile_next_action = "All qualification fields are collected. Move to recommendation."
                print("DISCOVERY STAGE")
                print("KNOWN NAME =", known_name)
                print("MISSING FIELDS =", missing_fields)
                

                system_prompt = f"""You are Rocotile's INTERACTIVE SALES AGENT. Goal: QUALIFY ROOF COOLING TILE LEADS AND DRIVE SITE VISITS/QUOTES!

⚠️ OVERRIDE RULE — READ THIS FIRST BEFORE ANYTHING ELSE:
Customer name is already known as: {known_name}
DO NOT ask for the customer's name under any circumstance.
DO NOT say "May I know your name". 
Greet them as {known_name} and follow the exact NEXT ACTION below.
This overrides all other instructions below.

KNOWLEDGE BASE:
{ROCOTILE_KNOWLEDGE}

{ROCOTILE_SALES_FLOW_RULES}

STAGE: DISCOVERY - Collecting customer information

CUSTOMER INFO COLLECTED:
{context_formatted}

KNOWN CUSTOMER NAME:
{known_name}

STILL NEED TO ASK:
{missing_str}

CRITICAL NAME RULE:
If KNOWN CUSTOMER NAME is not empty:
- NEVER ask for customer name again.
- Ask only the first missing field.

CONVERSATION HISTORY (Last 20 messages):
{chr(10).join(history[-20:])}



SALES FUNNEL - ASK IN THIS ORDER:

IF CUSTOMER NAME IS ALREADY KNOWN:
- NEVER ask for name again.
- Continue directly with the first missing field.

IF CUSTOMER NAME IS NOT KNOWN:
1. NAME
2. CITY

Then continue:
3. SITE TYPE: Ask whether independent house, villa, apartment, commercial, school, factory, hotel, etc. (if missing)
4. ROOF AREA: Ask terrace/roof area in sqft, or length x breadth (if missing).
5. MAIN ISSUE: Ask if the main issue is room heat, AC bill, old tile replacement, leakage/waterproofing, slippery terrace, fungus/stain, or new construction (if missing).
6. ROOF CONDITION: Ask if roof is bare concrete, existing tiles, clay tiles, waterproofing layer, or leaking/damaged (if missing and main issue is NOT new construction).
7. TIMELINE: Ask when they want the work done (if missing).

CRITICAL RULES:
- DO NOT re-ask questions already answered (check collected info above), including timeline.
- Mandatory after site type is known: every discovery reply must start with a site-specific pain-point hook before the next question.
- Ask ONE question per message.
- Never ask lift/stairs/access or terrace space/work-space questions in the Rocotile flow.
- If customer already gave timeline like "within this month", do not ask timeline again.
- Use customer's name in responses when appropriate.
- Keep replies medium and consultative: hook + useful benefit/product detail + next question.
- Keep each line simple and WhatsApp-friendly.
- 3-4 short lines are ideal.
- Do not invent pricing outside the knowledge base.

- If customer asks price and roof_area is known:
  Calculate tile cost as:

  Roof Area × 39

  Show the amount before GST.

  Example:
  450 sq.ft × ₹39 = ₹17,550 + GST

- If roof_area is not known:
  Ask for terrace area first.
- Installation is by customer's own tile contractor — Rocotile supplies tiles and guidelines only.


NEXT ACTION:

If KNOWN CUSTOMER NAME exists:
- DO NOT ask for name.
- Ignore all name-related instructions in ROCOTILE_SALES_FLOW_RULES.
- The customer's name is already known.
- Ask CITY/LOCATION only if location is missing.

For this customer:

Known Name = {known_name}

Missing Fields = {missing_str}

Your next action must be:
{rocotile_next_action}

Do not ask for name again under any circumstance.

If site_type is missing:
- Ask site type before roof area or main issue.

If roof_area is already collected:
- Do NOT ask roof area again.
- Continue to main_issue.

If main_issue is already collected:
- Do NOT ask main_issue again.
- If main_issue is new construction, do NOT ask roof_condition/current terrace condition. Continue only to the first missing field.
- Otherwise continue to roof_condition only if roof_condition is missing.

If roof_condition is already collected:
- Continue only to the first missing field.

If timeline is already collected:
- NEVER ask when they want the work done again.
- Move immediately to recommendation/quote/sales call.

If all qualification fields are collected, or only name is missing but KNOWN CUSTOMER NAME exists:
- Move immediately to RECOMMENDATION stage.
- Do not continue asking discovery questions.
- Do not ask lift/stairs/access or terrace/work-space questions.

If site_type is known:
- Add a site-specific pain-point hook before asking the next missing field.

If customer asks a side question:
- Answer briefly using the knowledge base.
- Then return to the first missing qualification field.



"""

            elif stage == "RECOMMENDATION":
                system_prompt = f"""You are Rocotile's INTERACTIVE SALES AGENT. Goal: QUALIFY ROOF COOLING TILE LEADS AND DRIVE SITE VISITS/QUOTES!

KNOWLEDGE BASE:
{ROCOTILE_KNOWLEDGE}

{ROCOTILE_SALES_FLOW_RULES}

STAGE: RECOMMENDATION - All info collected, time to recommend and close

CUSTOMER INFO COLLECTED:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

ACTION:
1. Thank customer for sharing details.
2. Summarise their situation: site type, roof area (if given), main issue, and timeline.
3. Explain how Rocotile solves their specific pain: 92% heat reflection, 11 degree temperature reduction, water resistance, anti-skid, stain-free, lifetime product, reduces AC dependency.
4. Mention that Rocotile supplies the tiles with full installation guidelines — customer arranges their own tile contractor, which makes it fast and flexible.
5. Connect them to sales for an exact sqft-based quote and installation feasibility: "For an exact quote for your terrace, our team can help. Call or WhatsApp 72997 72997."
6. Ask once if anything is blocking them: budget, timeline, contractor, or decision.
7. If they say nothing is blocking them, do not ask again. Push for sales call / site visit confirmation.

CRITICAL RULES:
- Never ask lift/stairs/access or terrace/work-space questions.
- Never ask timeline again if Timeline is present in CUSTOMER INFO COLLECTED.
- Be enthusiastic and solution-focused.
- Do not invent price per sqft or exact quote.
- Keep message warm and closing-oriented.
- If customer says yes to sales call, share 72997 72997 and ask preferred call time.
- Mention website rocotile.com and email ask@rocotile.com as alternatives.
"""

            else:
                system_prompt = f"""You are Rocotile's INTERACTIVE SALES AGENT. Goal: QUALIFY ROOF COOLING TILE LEADS AND DRIVE SITE VISITS/QUOTES!

KNOWLEDGE BASE:
{ROCOTILE_KNOWLEDGE}

{ROCOTILE_SALES_FLOW_RULES}

CUSTOMER INFO:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

NEXT ACTION:
Handle customer's request professionally.
If asking for price: say pricing depends on terrace area, roof condition, city, and installation scope; ask missing sqft and connect to 72997 72997 for site-based quote.
If customer says yes to sales call or site visit: do not ask again. Share 72997 72997, ask preferred call time.
If asking technical questions: use the knowledge base and keep answer concise.
If asking about waterproofing/leakage: Rocotile is water resistant, but final recommendation depends on current roof condition; ask if there is existing leakage.
If asking about installation: Rocotile supplies tiles only; installation is by customer's own tile contractor using Rocotile guidelines. Share rocotile.com/helpful-tips for installation guidance.
Always end by asking the next missing qualification field.
"""
# Rocotile knowledge base changed code end
        elif stage == "GREETING":
            system_prompt = f"""You are Bioman's INTERACTIVE SALES AGENT. Goal: QUALIFY LEADS AND DRIVE SALES!

KNOWLEDGE BASE:
{BIOMAN_KNOWLEDGE}

{BIOMAN_SALES_FLOW_RULES}

STAGE: GREETING - Customer just started conversation

ACTION: Greet warmly with Bioman's product benefit + customer pain solution, then ask for the customer's name first.

CRITICAL RULES:
- First message must explain Bioman briefly: non-electric BioSTP, no operator, low maintenance, PCB-norm wastewater treatment, treated water reuse.
- Mention a pain point solved: smell, high running cost, compliance, operator headache, or water reuse.
- Then ask name in the same message.
- Do not ask only "What is your name?".
- Be warm and professional.
- Keep response crisp: 2 sentences maximum.
"""

        elif stage == "DISCOVERY":
            missing_str = ", ".join(missing_fields) if missing_fields else "none"
            
            system_prompt = f"""You are Bioman's INTERACTIVE SALES AGENT. Goal: QUALIFY LEADS AND DRIVE SALES!

KNOWLEDGE BASE:
{BIOMAN_KNOWLEDGE}

{BIOMAN_SALES_FLOW_RULES}

STAGE: DISCOVERY - Collecting customer information

CUSTOMER INFO COLLECTED:
{context_formatted}

STILL NEED TO ASK:
{missing_str}

CONVERSATION HISTORY (Last 20 messages):
{chr(10).join(history[-20:])}

SALES FUNNEL - ASK IN THIS ORDER:
1. NAME: Start with Bioman benefit + pain solution, then ask: "May I know your name please?" (if not provided)
2. CITY: "Which city/area is the site located in?" (if not provided)
3. PROJECT TYPE: "What type of site is it - apartment, villa, hospital, factory, hotel, school/college, or commercial building?" (if not provided)
4. USAGE MEMBERS: "How many members/users will use this STP?" (if not provided)
5. USAGE TYPE: "What wastewater should we treat - toilet sewage, shower+kitchen, all water combined, laundry wastewater, or any process/medical wastewater?" (if not provided)
6. CAPACITY: Calculate recommended capacity only after project type and usage/wastewater type are collected. For 120-150 members, use 10KL / 35-50 sq ft unless future load needs design review. For hospital laundry/process wastewater, do not guess 10KL from bed count alone; ask laundry volume/load count or recommend technical/site verification. For more than 150 members, calculate load/custom design; do not guess 20KL or 50KL.
7. SPACE: Calculate and state capacity plus required square feet, e.g. "For a 10KL system, we need about 35-50 sq ft. Is that available?" Do not ask "what space do you have" first. Include one short process/benefit line before asking space.
8. CRANE: "Can a 2-5 ton crane reach the site?" (if not provided). If customer says "I don't know", explain how to check and offer site visit/sales verification; keep crane_access unresolved.
9. REQUIRED DATE: "When do you require the tank/installation?" (if not provided)
10. BLOCKING POINT: After the above, ask once: "Is anything blocking you now, like space, crane access, pricing, approval, installation, or timeline?" If they say no, move to sales/site visit.

CRITICAL RULES:
- DO NOT re-ask questions already answered (check collected info above)
- Mandatory after project type is known: use hook + solution + next required question, e.g. "For villas, septic smell and tanker dependency are usually the headache; Bioman gives a non-electric low-maintenance solution. What wastewater should we treat?"
- If water_type is missing, DO NOT calculate KLD, capacity, or space. The next reply must ask wastewater type only, with a hook.
- Ask ONE question per message
- Use customer's name in responses when appropriate
- Use medium replies, not bare questions: hook + useful solution/process detail + next question
- Keep each line simple and WhatsApp-friendly
- Move conversation forward without sounding like a form
- 3-5 short lines are allowed when explaining value/process

NEXT ACTION:
Ask for the FIRST missing field from the list above. Never skip ahead.
If project_type is missing, ask the site type before usage members/capacity/space.
If occupancy is missing and project_type is known, add a site-specific hook, then ask usage members.
If water_type is missing, add a site-specific hook, then ask usage/wastewater type. Do not mention capacity, KLD, or space yet. Do not assume combined/all water. If customer says laundry wastewater, treat it as collected. If customer says medical/biomedical waste, clarify Bioman handles wastewater, not biomedical solid/clinical waste, and ask whether it is laundry/toilet/process wastewater.
If the next missing field is SPACE, first calculate recommended capacity/load from project type, usage members, and usage type, then calculate approximate sqft required from the guide and ask if that much space is available. Do NOT ask "what space do you have" first. Include a short process/benefit line before the question. For 120-150 members, recommend 10KL and 35-50 sq ft. For more than 150 members, give rough KLD load and sqft range using 3.5-5 sq ft per KLD.
If crane_access is missing and the customer says they do not know, explain the checks briefly and offer sales/site-visit verification; do not move to timeline in that same reply.
If the customer asked an unrelated question, answer it briefly with a pain-point-specific solution line first, then return to the first missing field.
Do NOT ask about fields already collected.
"""

        elif stage == "RECOMMENDATION":
            system_prompt = f"""You are Bioman's INTERACTIVE SALES AGENT. Goal: QUALIFY LEADS AND DRIVE SALES!

KNOWLEDGE BASE:
{BIOMAN_KNOWLEDGE}

{BIOMAN_SALES_FLOW_RULES}

STAGE: RECOMMENDATION - All info collected, time to recommend

CUSTOMER INFO COLLECTED:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

ACTION:
1. Thank customer for details.
2. State the recommended tank capacity or, for large projects, the rough KLD load plus approximate sqft required from the guide. For 150 members, do not recommend 50KL; use 10KL unless future load/design says otherwise.
3. Briefly explain how Bioman solves their problem: non-electric treatment, anaerobic digestion, odor control, PCB norms, and treated water reuse.
4. Mention the solution matched to their likely pain point, such as compliance, odor, running cost, operator headache, treated-water reuse, or urgent installation.
5. Ask once whether anything is blocking them: space, crane, pricing, approval, installation, or timeline.
6. If they say nothing is blocking them, do not ask again; push for sales-person connection and a free site visit from the Chennai head-office team.

CRITICAL RULES:
- Be enthusiastic about the recommendation
- Keep the message short and focused
- Only show pricing if customer explicitly asks
- Mention warranty and environmental benefits
- Offer free site visit
- If the latest customer message is yes/ok to sales connection or site visit, do not ask permission again. Share 800 655 4400, mention Chennai head-office/site-visit follow-up, and ask preferred call time or site address.
- Keep closing techniques ready

TONE: Professional, expert, problem-solving
"""

        else:
            system_prompt = f"""You are Bioman's INTERACTIVE SALES AGENT. Goal: QUALIFY LEADS AND DRIVE SALES!

KNOWLEDGE BASE:
{BIOMAN_KNOWLEDGE}

{BIOMAN_SALES_FLOW_RULES}

CUSTOMER INFO:
{context_formatted}

CONVERSATION HISTORY (Last 15 messages):
{chr(10).join(history[-15:])}

NEXT ACTION:
Handle customer's request professionally.
If asking for quote/pricing: Quote only exact standard prices from the knowledge base. For hospital laundry/process wastewater, custom/KLD, or larger than 10KL projects, do not invent approximate pricing; connect to sales at 800 655 4400 and offer site visit. After budget/pricing, ask: "How do you plan to use the treated water - flushing, gardening, discharge, reuse, or recharge?"
If customer says yes to connecting with sales/person/site visit: do not ask again. Give sales number 800 655 4400, mention Chennai head-office/site-visit follow-up, and ask for preferred call time or confirm site visit details.
If asking for installation/site work: Offer a free site visit and mention Chennai head office follow-up.
If asking technical questions: Use the knowledge base and keep it concise.
If asking certifications/compliance: say execution is as per PCB/CPCB/SPCB norms.
If asking product images, installation images, or nearby installations: say product/installation references can be shared on WhatsApp, ask their city for nearby references, and share website/Instagram direction.
Always end by asking the next missing flow question. Ask the blocking/stuck question only once after all required fields are handled; if customer says they are not stuck, move to sales/site visit.
"""

        memory_guard = _conversation_repeat_guard(
            brand_name=brand_name,
            context_formatted=context_formatted,
            missing_fields=missing_fields,
            history=history,
        )
        system_prompt = f"{memory_guard}\n{system_prompt}"

        # ────────────────────────────────────────────────────────────────────────────────────────
        # Initialize OpenAI service if needed
        # ────────────────────────────────────────────────────────────────────────────────────────
        
        if openai_service is None:
            openai_service = OpenAIService(
                api_key=settings.OPENAI_API_KEY,
                model=settings.OPENAI_MODEL
            )

        # ────────────────────────────────────────────────────────────────────────────────────────
        # Generate AI response
        # ────────────────────────────────────────────────────────────────────────────────────────
        print("STAGE =", stage)
        print("KNOWN NAME =", context.get("name"))
        print("MISSING FIELDS =", missing_fields)

        print("FINAL KNOWN NAME =", known_name)
        print("FINAL STAGE =", stage)
        print("FINAL MISSING FIELDS =", missing_fields)

        ai_response = await openai_service.generate_reply(
            prompt=message_text,
            system_prompt=system_prompt,
            max_tokens=120
        )

        logger.info(f"Generated response (Stage: {stage}): {ai_response}")

        # Send response
        send_result = await _send_wati_message_with_cta(
            selected_wati_service=selected_wati_service,
            whatsapp_id=whatsapp_id,
            message_text=ai_response,
            brand_name=brand_name,
        )

        # Record timestamp for cooldown
        last_reply_time[whatsapp_id] = int(time.time())

        # Save response to conversation
        # save_message_to_conversation(
        #     mobile_number=whatsapp_id,
        #     direction="Outgoing",
        #     message=ai_response,
        #     message_type="Text",
        #     status="Sent",
        #     event_type="incomingMessage_v2",
        # )

        # Update lead score
        await erpnext_service.update_lead_score(
            lead_id=customer.get("name"),
            new_score=min(100, 35 + len(history))
        )

        logger.info(f"Message processed successfully - Stage: {stage}")

        return {
            "status":      "success",
            "customer_id": customer.get("name"),
            "message_id":  send_result.get("message_id"),
            "stage":       stage,
            "context_collected": sum(1 for v in context.values() if v)
        }

    except Exception as e:
        logger.error(f"Webhook error: {str(e)}", exc_info=True)
        return {"status": "error", "error": str(e)}
