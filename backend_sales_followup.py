"""
Sales Follow-up Chat Backend - Claude + ERPNext Integration
FIXED VERSION - Proper CORS Configuration
"""

from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import anthropic
import json
from datetime import datetime
import requests
import os

# Initialize FastAPI
app = FastAPI(title="Sales Chat API - Backend Only")

# PROPER CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8080",
        "http://localhost:3000",
        "http://127.0.0.1:8080",
        "http://3.108.41.78:8080",
        "http://3.108.41.78",
        "https://3.108.41.78",
        "http://172.26.13.49:8080",
        "http://172.26.13.49",
        "*"  # Allow all origins (for development)
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=3600,
)

# Handle preflight requests
@app.options("/{full_path:path}")
async def preflight_handler(full_path: str):
    return {}

# Initialize Claude client
CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY")
try:
    client = anthropic.Anthropic(api_key=CLAUDE_API_KEY)
    print("✅ Claude API Key configured")
except Exception as e:
    print(f"❌ Claude API Error: {e}")

# ERPNext Configuration
ERPNEXT_URL = os.getenv("ERPNEXT_URL", "https://erp.itgenie.online")
ERPNEXT_API_KEY = os.getenv("ERPNEXT_API_KEY")
ERPNEXT_API_SECRET = os.getenv("ERPNEXT_API_SECRET")

print(f"✅ ERPNext URL: {ERPNEXT_URL}")

# Models
class ChatMessage(BaseModel):
    message: str
    session_user: Optional[str] = "rajesh@example.com"

# Track state per user
user_states = {}

def get_user_state(user_email: str):
    """Get or create user state"""
    if user_email not in user_states:
        user_states[user_email] = {
            "current_index": 0,
            "completed_count": 0,
            "followups": [],
            "loaded": False
        }
    return user_states[user_email]

def fetch_opportunities_from_erpnext(sales_person_email: str) -> List[dict]:
    """Fetch FOLLOW-UP opportunities from ERPNext"""
    try:
        url = f"{ERPNEXT_URL}/api/resource/Opportunity"
        
        filters = [
            ["owner", "=", sales_person_email],
            ["status", "=", "Follow-Up"]
        ]
        
        params = {
            "filters": json.dumps(filters),
            "fields": '["name", "party_name", "customer_name", "opportunity_value", "status", "contact_date", "expected_closing", "stage", "notes"]',
            "limit_page_length": 30,
            "order_by": "creation desc"
        }
        
        headers = {
            "Authorization": f"token {ERPNEXT_API_KEY}:{ERPNEXT_API_SECRET}",
            "Content-Type": "application/json"
        }
        
        print(f"🔄 Fetching Follow-Up opportunities for {sales_person_email}")
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        opportunities = data.get("data", [])
        
        print(f"✅ Fetched {len(opportunities)} opportunities")
        
        formatted_opps = []
        for i, opp in enumerate(opportunities):
            formatted_opp = {
                "id": i + 1,
                "name": opp.get("name", "Unknown"),
                "company": opp.get("party_name", opp.get("customer_name", "N/A")),
                "amount": int(opp.get("opportunity_value", 0)),
                "status": opp.get("status", "Follow-Up"),
                "lastContact": opp.get("contact_date", "Not contacted"),
                "action": opp.get("stage", "Call"),
                "notes": opp.get("notes", ""),
                "expected_closing": opp.get("expected_closing", ""),
                "erpnext_id": opp.get("name", "")
            }
            formatted_opps.append(formatted_opp)
        
        return formatted_opps
    
    except Exception as e:
        print(f"❌ Error fetching from ERPNext: {str(e)}")
        return []

def update_opportunity_in_erpnext(opp_name: str, status: str, notes: str = None):
    """Update opportunity in ERPNext"""
    try:
        url = f"{ERPNEXT_URL}/api/resource/Opportunity/{opp_name}"
        
        headers = {
            "Authorization": f"token {ERPNEXT_API_KEY}:{ERPNEXT_API_SECRET}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "status": status,
            "contact_date": datetime.now().strftime("%Y-%m-%d")
        }
        
        if notes:
            payload["notes"] = notes
        
        print(f"🔄 Updating {opp_name} to {status}")
        response = requests.put(url, json=payload, headers=headers, timeout=10)
        response.raise_for_status()
        
        print(f"✅ Updated {opp_name}")
        return True
    
    except Exception as e:
        print(f"❌ Error updating: {str(e)}")
        return False

# Claude System Prompt
SYSTEM_PROMPT = """You are a Sales Follow-up Assistant.
Users speak in TANGLISH (Tamil + English).
Respond briefly (2-3 lines) in Tanglish.
Understand: show, complete, skip, add note, progress."""

@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "service": "Sales Chat Backend",
        "status": "running",
        "cors": "enabled",
        "endpoints": {
            "health": "/health",
            "chat": "/api/chat",
            "followups": "/api/followups",
            "followups_current": "/api/followups/current"
        }
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "Sales Chat API",
        "claude_connected": True,
        "erpnext_url": ERPNEXT_URL,
        "cors": "enabled"
    }

@app.post("/api/chat")
async def chat(message: ChatMessage):
    """Chat endpoint - Main interaction point"""
    try:
        user_email = message.session_user or "rajesh@example.com"
        user_message = message.message.strip()
        
        if not user_message:
            return {"error": "Empty message", "response": "Please type something"}
        
        state = get_user_state(user_email)
        
        # Load opportunities if not loaded
        if not state["loaded"] or not state["followups"]:
            state["followups"] = fetch_opportunities_from_erpnext(user_email)
            state["loaded"] = True
        
        # Get current opportunity
        current_followup = None
        if state["current_index"] < len(state["followups"]):
            current_followup = state["followups"][state["current_index"]]
        
        # Build context for Claude
        if current_followup:
            context_text = f"Current: {current_followup['company']} - {current_followup['name']} - Rs {current_followup['amount']}"
        else:
            context_text = "All opportunities completed"
        
        context = f"{context_text}\nUser said: {user_message}"
        
        # Call Claude
        print(f"\n💬 Processing: {user_message}")
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=300,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": context}]
        )
        
        claude_response = response.content[0].text
        
        # Process action
        message_lower = user_message.lower()
        action_taken = False
        
        if any(word in message_lower for word in ['complete', 'achu', 'mudippu', 'done']):
            if state["current_index"] < len(state["followups"]):
                current = state["followups"][state["current_index"]]
                note = user_message.split('-', 1)[1].strip() if '-' in user_message else ""
                
                update_opportunity_in_erpnext(current["erpnext_id"], "Contacted", note)
                state["completed_count"] += 1
                state["current_index"] += 1
                action_taken = True
        
        elif any(word in message_lower for word in ['skip', 'next', 'vera']):
            if state["current_index"] < len(state["followups"]):
                state["current_index"] += 1
                action_taken = True
        
        return {
            "status": "success",
            "response": claude_response,
            "action_taken": action_taken,
            "progress": {
                "completed": state["completed_count"],
                "total": len(state["followups"]),
                "remaining": len(state["followups"]) - state["completed_count"]
            }
        }
    
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        return {
            "status": "error",
            "error": str(e),
            "response": "Error processing request"
        }

@app.get("/api/followups")
async def get_followups(session_user: str = "rajesh@example.com"):
    """Get all Follow-Up opportunities"""
    try:
        print(f"\n📋 Getting followups for: {session_user}")
        state = get_user_state(session_user)
        if not state["followups"]:
            state["followups"] = fetch_opportunities_from_erpnext(session_user)
            state["loaded"] = True
        
        return {
            "status": "success",
            "total": len(state["followups"]),
            "completed": state["completed_count"],
            "remaining": len(state["followups"]) - state["completed_count"],
            "followups": state["followups"]
        }
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        return {"status": "error", "error": str(e)}

@app.get("/api/followups/current")
async def get_current_followup(session_user: str = "rajesh@example.com"):
    """Get current Follow-Up"""
    try:
        state = get_user_state(session_user)
        if not state["followups"]:
            state["followups"] = fetch_opportunities_from_erpnext(session_user)
            state["loaded"] = True
        
        if state["current_index"] >= len(state["followups"]):
            return {
                "status": "success",
                "message": "All opportunities completed!",
                "current": None
            }
        
        return {
            "status": "success",
            "index": state["current_index"],
            "total": len(state["followups"]),
            "current": state["followups"][state["current_index"]]
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}

if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*70)
    print("🚀 Sales Chat Backend - Starting with CORS Enabled")
    print("="*70)
    print(f"📍 Server: http://0.0.0.0:8001")
    print(f"📍 Health: http://localhost:8001/health")
    print(f"📍 Chat: POST http://localhost:8001/api/chat")
    print(f"📍 Followups: http://localhost:8001/api/followups")
    print(f"✅ CORS: Enabled for all origins")
    print("="*70 + "\n")
    
    uvicorn.run(app, host="0.0.0.0", port=8001)