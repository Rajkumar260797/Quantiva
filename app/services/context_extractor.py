# app/services/context_extractor.py

import re
from typing import Dict, List

class ConversationContextExtractor:
    """
    Intelligently parses conversation history and extracts customer information
    Handles natural language input from WhatsApp conversations
    Works with existing WhatsApp Conversation doctype
    """
    
    REQUIRED_FIELDS = ['name', 'location', 'project_type', 'occupancy', 'water_type', 'space', 'crane_access', 'timeline']
    FIELD_ORDER = ['name', 'location', 'project_type', 'occupancy', 'water_type', 'space', 'crane_access', 'timeline']
    
    def extract_from_history(self, messages: List[str]) -> Dict:
        """
        Parse conversation messages and extract customer information
        
        Args:
            messages: List of message strings like ["Customer: Hi", "Bioman: Hello", ...]
        
        Returns:
            Dict with keys: name, location, project_type, occupancy, water_type, space, crane_access, timeline
        """
        
        context = {
            'name': None,
            'location': None,
            'project_type': None,
            'occupancy': None,
            'water_type': None,
            'space': None,
            'crane_access': None,
            'timeline': None,
            'treated_water_use': None,
        }
        
        # Combine all customer messages into one text for easier pattern matching
        customer_messages = []
        for msg in messages:
            if msg.startswith("Customer:"):
                text = msg.replace("Customer:", "").strip()
                customer_messages.append(text.lower())
        
        combined_text = " ".join(customer_messages)
        
        # Extract fields in order
        context['name'] = self._extract_name(messages, combined_text)
        context['location'] = self._extract_location(combined_text)
        context['project_type'] = self._extract_project_type(combined_text)
        context['occupancy'] = self._extract_occupancy(combined_text)
        context['water_type'] = self._extract_water_type(messages, combined_text)
        context['space'] = self._extract_space(messages, combined_text)
        context['crane_access'] = self._extract_crane_access(messages, combined_text)
        context['timeline'] = self._extract_timeline(combined_text)
        context['treated_water_use'] = self._extract_treated_water_use(combined_text)
        
        return context
    
    def _extract_name(self, messages: List[str], combined_text: str) -> str:
        """Extract customer name only from an explicit name answer."""
        skip = {
            'hi', 'hello', 'hey', 'yes', 'no', 'ok', 'okay', 'thanks', 'thank you',
            'price', 'rate', 'quote', 'apartment', 'flat', 'villa', 'house',
            'hospital', 'factory', 'hotel', 'school', 'college', 'commercial',
            'toilet', 'shower', 'kitchen', 'laundry', 'all water', 'combined',
            'available', 'not available', 'immediate', 'urgent', 'today', 'tomorrow',
            'this week', 'next week', 'this month', 'next month',
        }
        requirement_pattern = re.compile(
            r"\b(apartment|flat|villa|house|hospital|factory|hotel|school|college|"
            r"commercial|stp|septic|biostp|bio stp|water|wastewater|toilet|"
            r"shower|kitchen|laundry|combined|crane|space|sqft|sq ft|price|quote|"
            r"urgent|immediate|today|tomorrow|week|month)\b",
            re.IGNORECASE,
        )

        answer = self._latest_customer_answer_after_bot_question(messages, ['name', 'may i know your name'])
        if answer:
            answer = answer.strip()
            lowered = answer.lower()
            if lowered not in skip and not requirement_pattern.search(answer) and not re.search(r'\d', answer):
                if 1 <= len(answer.split()) <= 4:
                    return answer.title()

        for msg in messages:
            if not msg.startswith("Customer:"):
                continue
            text = msg.replace("Customer:", "", 1).strip()
            explicit_match = re.search(
                r"\b(?:my name is|i am|i'm|this is)\s+([a-z][a-z .'-]{1,40})",
                text,
                re.IGNORECASE,
            )
            if explicit_match:
                name = explicit_match.group(1).strip(" .'-")
                if name and name.lower() not in skip and not requirement_pattern.search(name):
                    return name.title()

        return None
    
    def _extract_location(self, combined_text: str) -> str:
        """Extract city/location from text"""
        cities = ['bangalore', 'bengaluru', 'delhi', 'mumbai', 'hyderabad', 'pune', 
                  'chennai', 'kochi', 'cochin', 'thiruvananthapuram', 'trivandrum',
                  'coimbatore', 'madurai', 'salem', 'vijayawada', 'vizag', 'visakhapatnam',
                  'gurugram', 'noida', 'gurgaon', 'jaipur', 'ahmedabad', 'surat',
                  'kolkata', 'lucknow', 'chandigarh', 'indore', 'nagpur']
        
        for city in cities:
            if city in combined_text:
                return city.capitalize()
        
        return None
    
    def _extract_project_type(self, combined_text: str) -> str:
        """Extract building/site type."""
        project_types = {
            'Apartment': ['apartment', 'flat', 'residential building', 'gated community'],
            'Villa': ['villa', 'independent house', 'farmhouse', 'bungalow'],
            'Hospital': ['hospital', 'clinic', 'healthcare', 'medical'],
            'Factory': ['factory', 'industry', 'industrial', 'manufacturing', 'warehouse'],
            'Hotel': ['hotel', 'resort', 'restaurant', 'lodge'],
            'School/College': ['school', 'college', 'hostel', 'institution', 'university'],
            'Commercial Building': ['commercial', 'office', 'mall', 'complex', 'it park'],
        }

        for label, keywords in project_types.items():
            if any(keyword in combined_text for keyword in keywords):
                return label

        return None
    
    def _extract_occupancy(self, combined_text: str) -> str:
        """Extract number of people/occupancy or hospital beds."""
        bed_pattern = r'(\d+)\s*(?:bed|beds|bedded|beded)'
        bed_match = re.search(bed_pattern, combined_text)
        if bed_match:
            return f"{bed_match.group(1)} beds"

        occupancy_pattern = r'(\d+)\s*(?:people|members|persons|occupants|users|usage members|family|families|person|pax)'
        match = re.search(occupancy_pattern, combined_text)
        if match:
            return match.group(1)
        
        # Sometimes just a number mentioned
        numbers = re.findall(r'\d+', combined_text)
        if numbers:
            return numbers[0]
        
        return None
    
    def _extract_water_type(self, messages: List[str], combined_text: str) -> str:
        """Extract water/wastewater type."""
        if 'laundry' in combined_text:
            return 'Laundry wastewater'

        if 'medical waste water' in combined_text or 'medical wastewater' in combined_text:
            return 'Hospital medical wastewater'

        if 'medical waste' in combined_text or 'biomedical waste' in combined_text or 'bio medical waste' in combined_text:
            return 'Medical/biomedical waste inquiry'

        if 'combined' in combined_text or 'combines' in combined_text or 'all combined' in combined_text or 'all water' in combined_text or 'toilet shower kitchen' in combined_text:
            return 'Combined (toilet + shower + kitchen)'

        if re.search(r"\ball\b", combined_text):
            return 'Combined (toilet + shower + kitchen)'
        
        if 'blackwater' in combined_text or 'black water' in combined_text or 'toilet only' in combined_text:
            return 'Blackwater (toilet only)'
        
        if 'greywater' in combined_text or 'grey water' in combined_text or ('shower' in combined_text and 'kitchen' in combined_text):
            return 'Greywater (shower + kitchen)'

        answer = self._latest_customer_answer_after_bot_question(messages, ['wastewater', 'water', 'toilet', 'shower', 'kitchen', 'laundry'])
        if answer:
            if re.search(r"\b(all|all water|combined|combines|all combined)\b", answer):
                return 'Combined (toilet + shower + kitchen)'
            if 'laundry' in answer:
                return 'Laundry wastewater'
            if re.search(r"\b(toilet|blackwater|black water)\b", answer):
                return 'Blackwater (toilet only)'
            if 'grey' in answer or ('shower' in answer and 'kitchen' in answer):
                return 'Greywater (shower + kitchen)'
        
        return None
    
    def _extract_space(self, messages: List[str], combined_text: str) -> str:
        """Extract available space in sqft or contextual availability answer."""
        space_pattern = r'(\d+)\s*(?:sqft|sq\.?ft|square feet|sq\.?m|sqm|square meters)'
        match = re.search(space_pattern, combined_text)
        if match:
            return f"{match.group(1)} sqft"

        answer = self._latest_customer_answer_after_bot_question(messages, ['space', 'sqft', 'sq ft', 'square feet', 'stp area'])
        if answer:
            if self._is_yes(answer):
                return 'Available'
            if self._is_no(answer):
                return 'Not available'
        
        return None
    
    def _extract_crane_access(self, messages: List[str], combined_text: str) -> str:
        """Extract whether crane can access the property."""
        crane_phrases = [
            r"crane\s+(?:can\s+)?(?:come|reach|access|available)",
            r"(?:yes|available|possible)\s+.*crane",
            r"(?:no|not possible|cannot|can't|cant)\s+.*crane",
        ]
        if any(re.search(pattern, combined_text) for pattern in crane_phrases):
            no_crane_pattern = r"\b(no|not possible|cannot|can't|cant)\b.*crane|crane.*\b(no|not possible|cannot|can't|cant)\b"
            if re.search(no_crane_pattern, combined_text):
                return 'No'
            return 'Yes'

        answer = self._latest_customer_answer_after_bot_question(messages, ['crane'])
        if answer:
            if self._is_yes(answer):
                return 'Yes'
            if self._is_no(answer):
                return 'No'
        
        return None

    def _extract_work_space(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['space', 'clear', 'stack', 'storage', 'keep material', 'work area']
        )
        space_text = answer or ''

        if re.search(r"\b(yes|available|clear|ok|okay|possible|space is there|space available)\b", space_text):
            return 'Space available'
        if re.search(r"\b(no|not available|no space|small space|tight|blocked|not clear)\b", space_text):
            return 'Space constraint'
        return None

    def _latest_customer_answer_after_bot_question(self, messages: List[str], question_keywords: List[str]) -> str:
        """Find latest customer reply after a Bioman question containing any keyword."""
        last_bot_question = None
        latest_answer = None

        for msg in messages:
            if msg.startswith('Bioman:'):
                bot_text = msg.replace('Bioman:', '').strip().lower()
                last_bot_question = bot_text if any(keyword in bot_text for keyword in question_keywords) else None
            elif msg.startswith('Customer:') and last_bot_question:
                latest_answer = msg.replace('Customer:', '').strip().lower()
                last_bot_question = None

        return latest_answer

    def _is_yes(self, text: str) -> bool:
        if re.search(r"\b(no problem|no issue|no issues)\b", text):
            return True
        return bool(re.search(r"\b(y|yes|yse|yeah|ok|okay|available|possible|it is available|its available)\b", text))

    def _is_no(self, text: str) -> bool:
        if re.search(r"\b(no problem|no issue|no issues)\b", text):
            return False
        return bool(re.search(r"\b(no|not available|not possible|cannot|can't|cant)\b", text))
    
    def _extract_treated_water_use(self, combined_text: str) -> str:
        """Extract intended treated-water reuse/disposal."""
        uses = {
            'Flushing': ['flushing', 'toilet reuse'],
            'Gardening/Landscaping': ['gardening', 'garden', 'landscaping', 'plants'],
            'Laundry reuse': ['reuse for laundry', 'laundry reuse'],
            'Discharge/PCB disposal': ['discharge', 'dispose', 'disposal', 'pcb'],
            'Groundwater recharge': ['recharge', 'percolation'],
            'Irrigation': ['irrigation'],
        }
        for label, keywords in uses.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        return None

    def _extract_timeline(self, combined_text: str) -> str:
        """Extract timeline/urgency"""
        if re.search(r"\b(?:within\s+)?1\s*day\b|\btomorrow\b", combined_text):
            return 'Within 1 day'
        if re.search(r"\b\d+\s*days?\b", combined_text):
            match = re.search(r"\b(\d+)\s*days?\b", combined_text)
            return f"Within {match.group(1)} days"

        timeline_keywords = {
            'immediate': 'ASAP/Immediate',
            'urgent': 'Urgent',
            'soon': 'Soon',
            'week': 'This week',
            'month': 'This month',
            'next': 'Next month',
            'later': 'Later',
        }
        
        for keyword, value in timeline_keywords.items():
            if keyword in combined_text:
                return value
        
        return None
    
    def get_conversation_stage(self, context: Dict) -> str:
        """
        Determine conversation stage based on extracted context
        
        Returns:
            - "GREETING": Just started
            - "DISCOVERY": Collecting info
            - "RECOMMENDATION": All info collected
            - "CLOSING": Ready for quote
        """
        filled_fields = sum(1 for v in context.values() if v is not None)
        
        if filled_fields == 0:
            return "GREETING"
        elif any(context.get(field) is None for field in self.FIELD_ORDER):
            return "DISCOVERY"
        else:
            return "RECOMMENDATION"
    
    def get_missing_fields(self, context: Dict) -> List[str]:
        """Return list of fields not yet collected"""
        missing = []
        for field in self.FIELD_ORDER:
            if context.get(field) is None:
                missing.append(field)
        
        return missing
    
    def format_context_for_prompt(self, context: Dict) -> str:
        """Format extracted context for system prompt"""
        formatted = ""
        
        if context.get('name'):
            formatted += f"- Name: {context['name']}\n"
        if context.get('location'):
            formatted += f"- Location: {context['location']}\n"
        if context.get('project_type'):
            formatted += f"- Project Type: {context['project_type']}\n"
        if context.get('occupancy'):
            formatted += f"- Occupancy: {context['occupancy']} people\n"
        if context.get('water_type'):
            formatted += f"- Water Type: {context['water_type']}\n"
        if context.get('space'):
            formatted += f"- Space Available: {context['space']}\n"
        if context.get('crane_access'):
            formatted += f"- Crane Access: {context['crane_access']}\n"
        if context.get('timeline'):
            formatted += f"- Timeline: {context['timeline']}\n"
        if context.get('treated_water_use'):
            formatted += f"- Treated Water Use: {context['treated_water_use']}\n"
        
        return formatted if formatted else "No information collected yet"

class RocotileConversationContextExtractor:
    """Extracts Rocotile roof cooling tile lead details from WhatsApp history."""
    # changed on 29/05/2026
    REQUIRED_FIELDS = ['name', 'location', 'site_type', 'roof_area', 'main_issue', 'roof_condition', 'timeline']
    FIELD_ORDER = REQUIRED_FIELDS

    def extract_from_history(self, messages: List[str]) -> Dict:
        customer_messages = []
        for msg in messages:
            if msg.startswith("Customer:"):
                customer_messages.append(msg.replace("Customer:", "").strip().lower())

        combined_text = " ".join(customer_messages)
        return {
            'name': self._extract_name(messages),
            'location': self._extract_location(combined_text),
            'site_type': self._extract_site_type(combined_text),
            'roof_area': self._extract_roof_area(messages, combined_text),
            'main_issue': self._extract_main_issue(messages, combined_text),
            'roof_condition': self._extract_roof_condition(messages, combined_text),
            'timeline': self._extract_timeline(combined_text),
        }

    def _extract_name(self, messages: List[str]) -> str:
        skip = {
            'hi', 'hello', 'hey', 'hi rocotile', 'hello rocotile', 'rocotile',
            'yes', 'yse', 'no', 'ok', 'okay', 'thanks', 'thank you', 'price', 'rate',
            'villa', 'house', 'apartment', 'commercial', 'factory', 'hotel',
            'new construction', 'within this month', 'this month', 'next month', 'lift available'
        }
        requirement_pattern = re.compile(
            r"\b(rocotile|villa|house|apartment|commercial|factory|hotel|school|"
            r"sqft|square feet|construction|heat|leak|tile|roof|terrace|lift|stair|month|week)\b",
            re.IGNORECASE,
        )

        answer = self._latest_customer_answer_after_bot_question(messages, ['name', 'may i know your name'])
        if answer and answer.lower() not in skip and not requirement_pattern.search(answer) and not re.search(r'\d', answer):
            return answer.title()

        return None

    def _extract_location(self, combined_text: str) -> str:
        city_aliases = {
            'kovai': 'Coimbatore',
            'cbe': 'Coimbatore',
            'cochin': 'Kochi',
            'trivandrum': 'Thiruvananthapuram',
            'mysore': 'Mysuru',
            'trichy': 'Tiruchirappalli',
            'vizag': 'Visakhapatnam',
        }
        for alias, city_name in city_aliases.items():
            if re.search(rf'\b{re.escape(alias)}\b', combined_text):
                return city_name

        cities = ['bangalore', 'bengaluru', 'delhi', 'mumbai', 'hyderabad', 'pune',
                  'chennai', 'kochi', 'cochin', 'thiruvananthapuram', 'trivandrum',
                  'coimbatore', 'madurai', 'salem', 'vijayawada', 'vizag', 'visakhapatnam',
                  'mysore', 'mysuru', 'trichy', 'tiruchirappalli', 'pondicherry', 'vellore',
                  'tirunelveli', 'erode', 'tiruppur', 'hosur', 'mangalore']
        for city in cities:
            if city in combined_text:
                return city.capitalize()
        return None

    def _extract_site_type(self, combined_text: str) -> str:
        site_types = {
            'Independent House/Villa': ['independent house', 'individual house', 'villa', 'bungalow', 'home', 'house'],
            'Apartment': ['apartment', 'flat', 'residential building', 'gated community'],
            'Commercial Building': ['commercial', 'office', 'shop', 'mall', 'complex', 'it park'],
            'School/Institution': ['school', 'college', 'institution', 'university'],
            'Hotel/Resort': ['hotel', 'resort', 'restaurant'],
            'Factory/Warehouse': ['factory', 'warehouse', 'industry', 'industrial'],
        }
        for label, keywords in site_types.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        return None

    def _extract_roof_area(self, messages: List[str], combined_text: str) -> str:
        area_match = re.search(r'(\d+)\s*(?:sqft|sq\. ?ft|sq ft|square feet|sft)', combined_text)
        if area_match:
            return f"{area_match.group(1)} sqft"

        dimension_match = re.search(r'(\d+)\s*(?:x|\*)\s*(\d+)', combined_text)
        if dimension_match:
            length = int(dimension_match.group(1))
            breadth = int(dimension_match.group(2))
            return f"{length * breadth} sqft ({length} x {breadth})"

        answer = self._latest_customer_answer_after_bot_question(messages, ['area', 'sqft', 'square feet', 'terrace size', 'length', 'breadth'])
        if answer:
            number = re.search(r'\d+', answer)
            if number:
                return f"{number.group(0)} sqft"
        return None

    def _extract_main_issue(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['main issue', 'is your main issue']
        )
        issue_text = f"{answer or ''} {combined_text}".strip()

        if any(keyword in issue_text for keyword in ['new construction', 'new slab', 'new building']):
            return 'New construction'
        if answer and re.search(r"\b(both|heat and leakage|leakage and heat)\b", answer):
            return 'Heat + Leakage / waterproofing concern'

        issue_patterns = [
            ('Room heat / hot terrace', r"\b(heat|hot|temperature|summer|cooling|cool)\b"),
            ('High AC usage / electricity bill', r"\b(ac|a/c|electricity bill|eb bill|power bill)\b"),
            ('Leakage / waterproofing concern', r"\b(leak|leakage|waterproof|seepage)\b"),
            ('Old tile replacement', r"\b(old tile|replace|replacement|renovation|clay tile)\b"),
            ('Slippery terrace', r"\b(slippery|anti skid|antiskid|skid)\b"),
            ('Fungus / stain maintenance', r"\b(fungus|stain|moss|algae)\b"),
        ]
        for label, pattern in issue_patterns:
            if re.search(pattern, issue_text):
                return label
        return None

    def _extract_roof_condition(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['roof condition', 'current roof', 'bare concrete', 'existing tiles', 'clay tiles', 'waterproofing layer']
        )
        condition_text = f"{answer or ''} {combined_text}".strip()
        conditions = {
            'Bare concrete slab': ['bare concrete', 'concrete slab', 'plain slab', 'new slab', 'concrete'],
            'Existing tiles': ['existing tile', 'old tile', 'tiles already', 'clay tile'],
            'Waterproofing layer': ['waterproofing', 'water proofing', 'membrane'],
            'Damaged/leaking roof': ['leak', 'leakage', 'seepage', 'crack'],
        }
        for label, keywords in conditions.items():
            if any(keyword in condition_text for keyword in keywords):
                return label
        return None

    def _extract_access(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['lift', 'stair', 'stairs', 'material', 'move', 'access', 'carried']
        )
        access_text = f"{answer or ''} {combined_text}".strip()

        if re.search(r"\b(no\s+need\s+stair|no\s+stairs?|lift\s+(?:is\s+)?available|yes\s+lift|yse\s+lift|lift\s+available|elevator\s+available)\b", access_text):
            return 'Lift available'
        if re.search(r"\b(no\s+lift|lift\s+not|no\s+elevator|not\s+available|difficult)\b", access_text):
            return 'Lift not available / difficult access'
        if re.search(r"\b(stairs?|staircase|steps?)\b", access_text):
            return 'Stair access'
        if any(word in access_text for word in ['ground floor', 'first floor', 'second floor', 'third floor', 'terrace access']):
            return 'Roof access mentioned'
        if re.search(r"\b(yes|yse|available|possible|ok|okay)\b", access_text) and re.search(r"\b(lift|material|move|access|carried|roof)\b", access_text):
            return 'Access available'
        return None

    def _extract_work_space(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['space', 'clear', 'stack', 'storage', 'keep material', 'work area']
        )
        space_text = answer or ''

        if re.search(r"\b(yes|available|clear|ok|okay|possible|space is there|space available)\b", space_text):
            return 'Space available'
        if re.search(r"\b(no|not available|no space|small space|tight|blocked|not clear)\b", space_text):
            return 'Space constraint'
        return None

    def _latest_customer_answer_after_bot_question(self, messages: List[str], question_keywords: List[str]) -> str:
        last_bot_question = None
        latest_answer = None
        for msg in messages:
            if msg.startswith('Rocotile:'):
                bot_text = msg.replace('Rocotile:', '').strip().lower()
                last_bot_question = bot_text if any(keyword in bot_text for keyword in question_keywords) else None
            elif msg.startswith('Customer:') and last_bot_question:
                latest_answer = msg.replace('Customer:', '').strip().lower()
                last_bot_question = None
        return latest_answer

    # def _extract_timeline(self, combined_text: str) -> str:
    #     if re.search(r"\b(?:within\s+)?1\s*day\b|\btomorrow\b", combined_text):
    #         return 'Within 1 day'
    #     match = re.search(r"\b(\d+)\s*days?\b", combined_text)
    #     if match:
    #         return f"Within {match.group(1)} days"
    #     timeline_keywords = {
    #         'immediate': 'ASAP/Immediate',
    #         'urgent': 'Urgent',
    #         'soon': 'Soon',
    #         'week': 'This week',
    #         'month': 'This month',
    #         'next': 'Next month',
    #         'later': 'Later',
    #     }
    #     for keyword, value in timeline_keywords.items():
    #         if keyword in combined_text:
    #             return value
    #     return None


    def _extract_timeline(self, combined_text: str) -> str:

        # Capture exactly what customer typed
        month_match = re.search(
            r"((?:after\s+)?\d+\s*months?(?:\s+later)?|\d+\s*months?\s*after)",
            combined_text,
            re.IGNORECASE
        )

        if month_match:
            return month_match.group(1)

        day_match = re.search(
            r"((?:within\s+)?\d+\s*days?)",
            combined_text,
            re.IGNORECASE
        )

        if day_match:
            return day_match.group(1)

        if re.search(r"\b(within\s+)?this\s+month\b", combined_text, re.IGNORECASE):
            return 'Within this month'

        if re.search(r"\bnext\s+month\b", combined_text, re.IGNORECASE):
            return 'Next month'

        if re.search(r"\bthis\s+week\b", combined_text, re.IGNORECASE):
            return 'This week'

        if re.search(r"\bnext\s+week\b", combined_text, re.IGNORECASE):
            return 'Next week'

        return None

    

    # changed on 29/05/2026
    def get_conversation_stage(self, context: Dict) -> str:

        missing_fields = self.get_missing_fields(context)

        filled_fields = sum(1 for v in context.values() if v is not None)

        if filled_fields == 0:
            return "GREETING"

        if missing_fields:
            return "DISCOVERY"

        return "RECOMMENDATION"

    # def get_missing_fields(self, context: Dict) -> List[str]:
    #     return [field for field in self.FIELD_ORDER if context.get(field) is None]
    # changed on 29/05/2026
    def get_missing_fields(self, context: Dict) -> List[str]:

        required_fields = self.FIELD_ORDER.copy()

        # Skip roof condition for new construction projects
        if context.get("main_issue") == "New construction":
            if "roof_condition" in required_fields:
                required_fields.remove("roof_condition")

        return [
            field
            for field in required_fields
            if context.get(field) is None
        ]

    def format_context_for_prompt(self, context: Dict) -> str:
        labels = {
            'name': 'Name',
            'location': 'Location',
            'site_type': 'Site Type',
            'roof_area': 'Terrace/Roof Area',
            'main_issue': 'Main Issue',
            'roof_condition': 'Roof Condition',
            'timeline': 'Timeline',
        }
        formatted = ''.join(f"- {labels[key]}: {context[key]}\n" for key in self.FIELD_ORDER if context.get(key))
        return formatted if formatted else "No information collected yet"


class DsignDoorsConversationContextExtractor:
    """Extracts D'sign Doors lead details from WhatsApp history."""
    REQUIRED_FIELDS = ['name', 'product_type', 'pincode', 'area_type', 'quantity', 'material_preference', 'size', 'project_type', 'timeline', 'showroom_visit']
    FIELD_ORDER = REQUIRED_FIELDS

    def extract_from_history(self, messages: List[str]) -> Dict:
        customer_messages = []
        for msg in messages:
            if msg.startswith("Customer:"):
                customer_messages.append(msg.replace("Customer:", "").strip().lower())

        combined_text = " ".join(customer_messages)
        return {
            'name': self._extract_name(messages),
            'location': self._extract_location(combined_text),
            'product_type': self._extract_product_type(combined_text),
            'pincode': self._extract_pincode(messages, combined_text),
            'area_type': self._extract_area_type(combined_text),
            'quantity': self._extract_quantity(messages, combined_text),
            'material_preference': self._extract_material_preference(messages, combined_text),
            'size': self._extract_size(messages, combined_text),
            'project_type': self._extract_project_type(messages, combined_text),
            'timeline': self._extract_timeline(messages, combined_text),
            'showroom_visit': self._extract_showroom_visit(messages, combined_text),
        }

    def _extract_name(self, messages: List[str]) -> str:
        skip = {
            'hi', 'hello', 'hey', 'yes', 'no', 'ok', 'okay', 'thanks', 'thank you',
            'price', 'rate', 'door', 'doors', 'window', 'windows', 'hardware',
            'entrance door', 'main door', 'bedroom door', 'bathroom door', 'pooja door',
            'entrance', 'bedroom', 'bathroom', 'pooja', 'balcony', 'terrace', 'kitchen', 'office',
            'teak', 'wpc', 'frp', 'steel', 'wood', 'veneer', 'laminated', 'aluminium', 'upvc',
            'new', 'renovation', 'replacement', 'next week', 'tomorrow', 'today'
        }
        product_or_requirement = re.compile(
            r"\b(door|window|hardware|entrance|bedroom|bathroom|pooja|balcony|terrace|kitchen|office|"
            r"teak|wpc|frp|steel|wood|veneer|laminated|aluminium|upvc|new|renovation|replacement)\b",
            re.IGNORECASE,
        )

        answer = self._latest_customer_answer_after_bot_question(messages, ['name', 'may i know your name'])
        if answer and answer.lower() not in skip and not product_or_requirement.search(answer) and not re.search(r'\d', answer):
            return answer.title()

        return None

    def _extract_location(self, combined_text: str) -> str:
        cities = ['chennai', 'vanagaram', 'porur', 'anna nagar', 'tambaram', 'ambattur', 'avadi', 'velachery', 'madipakkam', 'chromepet', 'poonamallee', 'maduravoyal', 'coimbatore', 'madurai', 'trichy', 'salem', 'vellore', 'pondicherry', 'bangalore', 'bengaluru', 'hyderabad']
        for city in cities:
            if city in combined_text:
                return city.title()
        return None

    def _extract_product_type(self, combined_text: str) -> str:
        products = {
            'Door': ['door', 'doors', 'main door', 'bedroom door', 'bathroom door', 'pooja door'],
            'Window': ['window', 'windows', 'upvc', 'aluminium window', 'wood window'],
            'Hardware/Accessories': ['lock', 'locks', 'handle', 'handles', 'hinge', 'hinges', 'hardware', 'accessories', 'tower bolt', 'aldrop'],
            'Complete Package': ['complete package', 'full house', 'all doors', 'doors and windows'],
        }
        for label, keywords in products.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        return None

    def _extract_pincode(self, messages: List[str], combined_text: str) -> str:
        pincode_match = re.search(r"\b[1-9]\d{5}\b", combined_text)
        if pincode_match:
            return pincode_match.group(0)

        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['pincode', 'pin code', 'postal code', 'delivery location', 'delivery area']
        )
        if answer:
            pincode_match = re.search(r"\b[1-9]\d{5}\b", answer)
            if pincode_match:
                return pincode_match.group(0)
        return None

    def _extract_area_type(self, combined_text: str) -> str:
        areas = {
            'Entrance/Main Door': ['main door', 'entrance', 'front door'],
            'Bedroom': ['bedroom'],
            'Bathroom': ['bathroom', 'toilet', 'washroom'],
            'Pooja Room': ['pooja', 'puja', 'prayer'],
            'Balcony': ['balcony'],
            'Terrace': ['terrace'],
            'Kitchen': ['kitchen'],
            'Office/Commercial': ['office', 'commercial', 'shop', 'cabin'],
        }
        for label, keywords in areas.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        return None

    def _extract_material_preference(self, messages: List[str], combined_text: str) -> str:
        materials = {
            'Teak Wood': ['teak', 'teakwood', 'teak wood'],
            'Solid Wood': ['solid wood', 'wooden', 'wood door'],
            'Veneer': ['veneer'],
            'Engineered Wood': ['engineered wood', 'engineered'],
            'WPC': ['wpc'],
            'FRP': ['frp', 'fiber glass', 'fiberglass'],
            'Steel': ['steel'],
            'uPVC': ['upvc', 'u pvc'],
            'Aluminium': ['aluminium', 'aluminum'],
            'Laminated': ['laminated', 'laminate'],
            'Open to Suggestions': ['suggest', 'suggestion', 'any material', 'open to', 'not sure', 'confused'],
        }
        for label, keywords in materials.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        answer = self._latest_customer_answer_after_bot_question(messages, ['material', 'teak', 'wpc', 'steel', 'wood', 'preference'])
        if answer:
            for label, keywords in materials.items():
                if any(keyword in answer for keyword in keywords):
                    return label
        return None

    def _extract_size(self, messages: List[str], combined_text: str) -> str:
        size_match = re.search(r'(\d+(?:\.\d+)?)\s*(?:x|\*)\s*(\d+(?:\.\d+)?)\s*(?:feet|foot|ft|inch|inches|in)?', combined_text)
        if size_match:
            return f"{size_match.group(1)} x {size_match.group(2)}"
        dimension_match = re.search(r'(\d+)\s*(?:feet|foot|ft)\s*(?:by|x|\*)\s*(\d+)\s*(?:feet|foot|ft)', combined_text)
        if dimension_match:
            return f"{dimension_match.group(1)} ft x {dimension_match.group(2)} ft"
        answer = self._latest_customer_answer_after_bot_question(messages, ['size', 'measurement', 'opening'])
        if answer and re.search(r'\d', answer):
            return answer
        return None

    def _extract_quantity(self, messages: List[str], combined_text: str) -> str:
        qty_match = re.search(r'(\d+)\s*(?:doors?|windows?|pieces?|pcs|nos|numbers?)', combined_text)
        if qty_match:
            return qty_match.group(1)
        answer = self._latest_customer_answer_after_bot_question(messages, ['how many', 'quantity', 'pieces'])
        if answer:
            number = re.search(r'\d+', answer)
            if number:
                return number.group(0)
        return None

    def _extract_project_type(self, messages: List[str], combined_text: str) -> str:
        project_types = {
            'New Construction': ['new construction', 'new building', 'under construction', 'new house', 'new home'],
            'Renovation': ['renovation', 'renovate', 'remodel', 'interior work'],
            'Replacement': ['replace', 'replacement', 'old door', 'old window'],
            'Professional/Bulk': ['builder', 'architect', 'interior designer', 'designer', 'carpenter', 'contractor', 'project'],
        }
        for label, keywords in project_types.items():
            if any(keyword in combined_text for keyword in keywords):
                return label

        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['new construction', 'renovation', 'replacement', 'project', 'construction']
        )
        if answer:
            if re.search(r"\b(new|new house|new home|construction)\b", answer):
                return 'New Construction'
            if re.search(r"\b(renovation|renovate|interior|remodel)\b", answer):
                return 'Renovation'
            if re.search(r"\b(replacement|replace|old)\b", answer):
                return 'Replacement'
            if re.search(r"\b(builder|architect|designer|carpenter|contractor|bulk)\b", answer):
                return 'Professional/Bulk'
        return None

    def _extract_timeline(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(
            messages,
            ['when do you need', 'installed', 'delivered', 'timeline']
        )
        text = answer or combined_text
        if re.search(r"\b(?:within\s+)?1\s*day\b|\btomorrow\b", text):
            return 'Within 1 day' if '1' in text else 'Tomorrow'
        match = re.search(r"\b(\d+)\s*days?\b", text)
        if match:
            return f"Within {match.group(1)} days"
        if re.search(r"\bnext\s+week\b", text):
            return 'Next week'
        if re.search(r"\bthis\s+week\b", text):
            return 'This week'
        if re.search(r"\bnext\s+month\b", text):
            return 'Next month'
        timeline_keywords = {
            'immediate': 'ASAP/Immediate',
            'urgent': 'Urgent',
            'today': 'Today',
            'weekend': 'This weekend',
            'week': 'This week',
            'month': 'This month',
            'later': 'Later',
        }
        for keyword, value in timeline_keywords.items():
            if keyword in text:
                return value
        return None

    def _extract_showroom_visit(self, messages: List[str], combined_text: str) -> str:
        if any(phrase in combined_text for phrase in ['showroom', 'visit', 'come there', 'come showroom', 'vanagaram']):
            if re.search(r"\b(no|cannot|can't|cant|not possible)\b.*(?:showroom|visit)|(?:showroom|visit).*\b(no|cannot|can't|cant|not possible)\b", combined_text):
                return 'Not confirmed'
            return 'Interested/mentioned'
        answer = self._latest_customer_answer_after_bot_question(messages, ['showroom', 'visit', 'vanagaram'])
        if answer:
            if re.search(r"\b(yes|ok|okay|sure|will come|coming|possible|today|tomorrow|weekend)\b", answer):
                return answer
            if re.search(r"\b(no|cannot|can't|cant|not possible)\b", answer):
                return 'Not confirmed'
        return None

    def _latest_customer_answer_after_bot_question(self, messages: List[str], question_keywords: List[str]) -> str:
        last_bot_question = None
        latest_answer = None
        for msg in messages:
            if msg.startswith("D'sign Doors:"):
                bot_text = msg.replace("D'sign Doors:", "").strip().lower()
                last_bot_question = bot_text if any(keyword in bot_text for keyword in question_keywords) else None
            elif msg.startswith('Customer:') and last_bot_question:
                latest_answer = msg.replace('Customer:', '').strip().lower()
                last_bot_question = None
        return latest_answer

    def get_conversation_stage(self, context: Dict) -> str:
        filled_fields = sum(1 for v in context.values() if v is not None)
        if filled_fields == 0:
            return "GREETING"
        if self.get_missing_fields(context):
            return "DISCOVERY"
        return "RECOMMENDATION"

    def get_missing_fields(self, context: Dict) -> List[str]:
        return [field for field in self.FIELD_ORDER if context.get(field) is None]

    def format_context_for_prompt(self, context: Dict) -> str:
        labels = {
            'name': 'Name',
            'location': 'Location',
            'product_type': 'Product Type',
            'pincode': 'Delivery City/Pincode',
            'area_type': 'Area/Use',
            'quantity': 'Quantity',
            'material_preference': 'Material Preference',
            'size': 'Size',
            'project_type': 'Project Type',
            'timeline': 'Timeline',
            'showroom_visit': 'Showroom Visit',
        }
        formatted = ''.join(f"- {labels[key]}: {context[key]}\n" for key in self.FIELD_ORDER if context.get(key))
        return formatted if formatted else "No information collected yet"



class TimbeConversationContextExtractor:
    """Extracts Timbe uPVC window/door lead details from WhatsApp history."""
    REQUIRED_FIELDS = ['name', 'product_type', 'style', 'quantity', 'size', 'location', 'project_type', 'timeline', 'showroom_visit']
    FIELD_ORDER = REQUIRED_FIELDS

    def extract_from_history(self, messages: List[str]) -> Dict:
        customer_messages = []
        for msg in messages:
            if msg.startswith("Customer:"):
                customer_messages.append(msg.replace("Customer:", "").strip().lower())

        combined_text = " ".join(customer_messages)
        return {
            'name': self._extract_name(messages),
            'location': self._extract_location(combined_text),
            'product_type': self._extract_product_type(combined_text),
            'style': self._extract_style(messages, combined_text),
            'quantity': self._extract_quantity(messages, combined_text),
            'size': self._extract_size(messages, combined_text),
            'glass_grill_mesh': self._extract_glass_grill_mesh(combined_text),
            'color_preference': self._extract_color_preference(combined_text),
            'project_type': self._extract_project_type(messages, combined_text),
            'timeline': self._extract_timeline(messages, combined_text),
            'showroom_visit': self._extract_showroom_visit(messages, combined_text),
        }

    def _extract_name(self, messages: List[str]) -> str:
        skip = {
            'hi', 'hello', 'hey', 'yes', 'no', 'ok', 'okay', 'thanks', 'thank you',
            'price', 'rate', 'quote', 'window', 'windows', 'door', 'doors', 'upvc',
            'sliding', 'casement', 'fixed', 'combination', 'bathroom', 'french',
            'tilt and turn', 'grill', 'mesh', 'glass', 'new construction',
            'renovation', 'replacement', 'today', 'tomorrow', 'this week', 'next week'
        }
        requirement_pattern = re.compile(
            r"\b(upvc|window|door|sliding|casement|fixed|combination|bathroom|french|"
            r"tilt|turn|grill|mesh|glass|color|colour|new|renovation|replacement|quote|price)\b",
            re.IGNORECASE,
        )

        answer = self._latest_customer_answer_after_bot_question(messages, ['name', 'may i know your name'])
        if answer and answer.lower() not in skip and not requirement_pattern.search(answer) and not re.search(r'\d', answer):
            return answer.title()
        return None

    def _extract_location(self, combined_text: str) -> str:
        cities = [
            'chennai', 'vanagaram', 'porur', 'anna nagar', 'tambaram', 'ambattur',
            'avadi', 'velachery', 'madipakkam', 'chromepet', 'poonamallee',
            'maduravoyal', 'coimbatore', 'madurai', 'trichy', 'tiruchirappalli',
            'salem', 'vellore', 'pondicherry', 'hosur', 'bangalore', 'bengaluru',
            'erode', 'tiruppur', 'thanjavur', 'tirunelveli', 'nagercoil'
        ]
        for city in cities:
            if city in combined_text:
                return city.title()
        return None

    def _extract_product_type(self, combined_text: str) -> str:
        if re.search(r"\b(windows?\s+and\s+doors?|doors?\s+and\s+windows?|both)\b", combined_text):
            return 'Windows and Doors'
        if re.search(r"\bdoors?\b", combined_text):
            return 'uPVC Door'
        if re.search(r"\b(windows?|upvc)\b", combined_text):
            return 'uPVC Window'
        return None

    def _extract_style(self, messages: List[str], combined_text: str) -> str:
        styles = {
            'Sliding': ['sliding', 'slide'],
            'Casement/Openable': ['casement', 'openable', 'openable window', 'openable door'],
            'Fixed': ['fixed'],
            'Combination': ['combination', 'combo'],
            'Bathroom': ['bathroom', 'toilet', 'washroom'],
            'French': ['french'],
            'Tilt and Turn': ['tilt and turn', 'tilt turn'],
            'Special/Custom': ['special', 'custom', 'customized', 'customised', 'curve', 'curved', 'arch', 'angle', 'unique'],
        }
        for label, keywords in styles.items():
            if any(keyword in combined_text for keyword in keywords):
                return label

        answer = self._latest_customer_answer_after_bot_question(messages, ['style', 'sliding', 'casement', 'fixed', 'which type'])
        if answer:
            for label, keywords in styles.items():
                if any(keyword in answer for keyword in keywords):
                    return label
        return None

    def _extract_quantity(self, messages: List[str], combined_text: str) -> str:
        qty_match = re.search(
            r'(\d+)\s*(?:sliding|casement|openable|fixed|combination|french|bathroom|custom|upvc|u\s*pvc|\s)*\s*(?:windows?|doors?|pieces?|pcs|nos|numbers?)',
            combined_text
        )
        if qty_match:
            return qty_match.group(1)
        answer = self._latest_customer_answer_after_bot_question(messages, ['how many', 'quantity', 'pieces'])
        if answer:
            number = re.search(r'\d+', answer)
            if number:
                return number.group(0)
        return None

    def _extract_size(self, messages: List[str], combined_text: str) -> str:
        size_match = re.search(r'(\d+(?:\.\d+)?)\s*(?:x|\*|by)\s*(\d+(?:\.\d+)?)\s*(?:feet|foot|ft|inch|inches|in)?', combined_text)
        if size_match:
            return f"{size_match.group(1)} x {size_match.group(2)}"
        answer = self._latest_customer_answer_after_bot_question(messages, ['size', 'measurement', 'opening', 'width', 'height'])
        if answer and re.search(r'\d', answer):
            return answer
        return None

    def _extract_glass_grill_mesh(self, combined_text: str) -> str:
        selected = []
        if 'grill' in combined_text:
            selected.append('Grill')
        if 'mesh' in combined_text or 'mosquito' in combined_text or 'insect' in combined_text:
            selected.append('Mosquito mesh')
        if 'frosted' in combined_text:
            selected.append('Frosted glass')
        elif 'glass' in combined_text:
            selected.append('Glass requirement mentioned')
        return ', '.join(selected) if selected else None

    def _extract_color_preference(self, combined_text: str) -> str:
        if 'white' in combined_text:
            return 'White'
        if 'colour' in combined_text or 'color' in combined_text or 'wood finish' in combined_text or 'wooden finish' in combined_text:
            return 'Colored/wood finish'
        return None

    def _extract_project_type(self, messages: List[str], combined_text: str) -> str:
        project_types = {
            'New Construction': ['new construction', 'new building', 'under construction', 'new house', 'new home'],
            'Renovation': ['renovation', 'renovate', 'remodel', 'interior work'],
            'Replacement': ['replace', 'replacement', 'old window', 'old door'],
            'Professional/Bulk': ['builder', 'architect', 'interior designer', 'designer', 'contractor', 'project'],
        }
        for label, keywords in project_types.items():
            if any(keyword in combined_text for keyword in keywords):
                return label
        answer = self._latest_customer_answer_after_bot_question(messages, ['new construction', 'renovation', 'replacement', 'project'])
        if answer:
            if re.search(r"\b(new|construction)\b", answer):
                return 'New Construction'
            if re.search(r"\b(renovation|renovate|interior|remodel)\b", answer):
                return 'Renovation'
            if re.search(r"\b(replacement|replace|old)\b", answer):
                return 'Replacement'
            if re.search(r"\b(builder|architect|designer|contractor|bulk)\b", answer):
                return 'Professional/Bulk'
        return None

    def _extract_timeline(self, messages: List[str], combined_text: str) -> str:
        answer = self._latest_customer_answer_after_bot_question(messages, ['when do you need', 'installed', 'timeline', 'when'])
        text = answer or combined_text
        if re.search(r"\b(?:within\s+)?1\s*day\b|\btomorrow\b", text):
            return 'Within 1 day' if '1' in text else 'Tomorrow'
        match = re.search(r"\b(\d+)\s*days?\b", text)
        if match:
            return f"Within {match.group(1)} days"
        if re.search(r"\bnext\s+week\b", text):
            return 'Next week'
        if re.search(r"\bthis\s+week\b", text):
            return 'This week'
        if re.search(r"\bnext\s+month\b", text):
            return 'Next month'
        timeline_keywords = {
            'immediate': 'ASAP/Immediate',
            'urgent': 'Urgent',
            'today': 'Today',
            'weekend': 'This weekend',
            'week': 'This week',
            'month': 'This month',
            'later': 'Later',
        }
        for keyword, value in timeline_keywords.items():
            if keyword in text:
                return value
        return None

    def _extract_showroom_visit(self, messages: List[str], combined_text: str) -> str:
        if any(phrase in combined_text for phrase in ['showroom', 'visit', 'come there', 'come showroom', 'vanagaram']):
            if re.search(r"\b(no|cannot|can't|cant|not possible)\b.*(?:showroom|visit)|(?:showroom|visit).*\b(no|cannot|can't|cant|not possible)\b", combined_text):
                return 'Not confirmed'
            return 'Interested/mentioned'
        answer = self._latest_customer_answer_after_bot_question(messages, ['showroom', 'visit', 'vanagaram'])
        if answer:
            if re.search(r"\b(yes|ok|okay|sure|will come|coming|possible|today|tomorrow|weekend)\b", answer):
                return answer
            if re.search(r"\b(no|cannot|can't|cant|not possible)\b", answer):
                return 'Not confirmed'
        return None

    def _latest_customer_answer_after_bot_question(self, messages: List[str], question_keywords: List[str]) -> str:
        last_bot_question = None
        latest_answer = None
        for msg in messages:
            if msg.startswith("Timbe:"):
                bot_text = msg.replace("Timbe:", "").strip().lower()
                last_bot_question = bot_text if any(keyword in bot_text for keyword in question_keywords) else None
            elif msg.startswith('Customer:') and last_bot_question:
                latest_answer = msg.replace('Customer:', '').strip().lower()
                last_bot_question = None
        return latest_answer

    def get_conversation_stage(self, context: Dict) -> str:
        filled_fields = sum(1 for v in context.values() if v is not None)
        if filled_fields == 0:
            return "GREETING"
        if self.get_missing_fields(context):
            return "DISCOVERY"
        return "RECOMMENDATION"

    def get_missing_fields(self, context: Dict) -> List[str]:
        return [field for field in self.FIELD_ORDER if context.get(field) is None]

    def format_context_for_prompt(self, context: Dict) -> str:
        labels = {
            'name': 'Name',
            'location': 'Location',
            'product_type': 'Product Type',
            'style': 'Style',
            'quantity': 'Quantity',
            'size': 'Size',
            'glass_grill_mesh': 'Glass/Grill/Mesh',
            'color_preference': 'Color Preference',
            'project_type': 'Project Type',
            'timeline': 'Timeline',
            'showroom_visit': 'Showroom Visit',
        }
        ordered_keys = self.FIELD_ORDER + ['glass_grill_mesh', 'color_preference']
        formatted = ''.join(f"- {labels[key]}: {context[key]}\n" for key in ordered_keys if context.get(key))
        return formatted if formatted else "No information collected yet"
