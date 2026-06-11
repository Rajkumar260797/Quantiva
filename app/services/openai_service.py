from openai import AsyncOpenAI
import logging

logger = logging.getLogger(__name__)

class OpenAIService:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model
        logger.info(f"OpenAIService: {model}")
    
    async def generate_reply(self, prompt: str, system_prompt=None, max_tokens: int = 250, temperature: float = 0.7):
        try:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})
            
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature
            )
            
            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"OpenAI error: {str(e)}")
            return "Error. Try again."

    async def describe_image(self, image_url: str, prompt: str, max_tokens: int = 180, temperature: float = 0.2):
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": image_url,
                                    "detail": "low",
                                },
                            },
                        ],
                    }
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )

            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"OpenAI image error: {str(e)}")
            return None

