
"""Claude AI integration"""



import anthropic

import logging



logger = logging.getLogger(__name__)





class ClaudeService:

    """Claude AI client"""

    

    def __init__(self, api_key: str):

        self.client = anthropic.Anthropic(api_key=api_key)

    

    async def generate_reply(

        self,

        customer_message: str,

        system_prompt: str,

        max_tokens: int = 300,

        temperature: float = 0.3

    ) -> str:

        """Generate AI reply"""

        

        try:

            response = self.client.messages.create(

                model="claude-opus-4-6",

                max_tokens=max_tokens,

                temperature=temperature,

                system=system_prompt,

                messages=[

                    {"role": "user", "content": customer_message}

                ]

            )

            

            reply = response.content[0].text.strip()

            logger.info(f"Generated reply: {len(reply)} chars")

            return reply

        

        except Exception as e:

            logger.error(f"Claude error: {str(e)}")

            return "Thanks for your message. Our Bioman expert will assist you shortly."

