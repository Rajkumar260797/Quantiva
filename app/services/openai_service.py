from openai import AsyncOpenAI
import logging
import re

logger = logging.getLogger(__name__)

WHATSAPP_REPLY_STYLE = """

MANDATORY WHATSAPP REPLY STYLE:
- Keep the reply very short: max 2 short lines and max 35 words.
- Use one attractive benefit only; do not list multiple benefits.
- Ask only one clear next question.
- No bullet list, no long paragraph, no repeated details.
- Sound warm, direct, and sales-friendly.
"""


class OpenAIService:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model
        logger.info(f"OpenAIService: {model}")

    def _with_reply_style(self, system_prompt):
        if system_prompt:
            return f"{system_prompt}{WHATSAPP_REPLY_STYLE}"
        return WHATSAPP_REPLY_STYLE.strip()

    def _compact_reply(self, reply: str, max_words: int = 35) -> str:
        reply = "\n".join(line.strip() for line in str(reply or "").splitlines() if line.strip())
        if not reply:
            return ""

        sentences = re.split(r"(?<=[.!?])\s+", reply)
        kept = []
        for sentence in sentences:
            candidate = " ".join(kept + [sentence]).strip()
            if len(candidate.split()) > max_words and kept:
                break
            kept.append(sentence)
            if len(candidate.split()) >= max_words:
                break

        compact = " ".join(kept).strip() or reply
        if "?" in reply and "?" not in compact:
            question = next((sentence.strip() for sentence in sentences if "?" in sentence), "")
            first = kept[0].strip() if kept else ""
            compact = " ".join(part for part in [first, question] if part)

        words = compact.split()
        if len(words) > max_words:
            compact = " ".join(words[:max_words]).rstrip(",;:") + "."

        parts = re.split(r"(?<=[.!?])\s+", compact, maxsplit=1)
        return "\n".join(part.strip() for part in parts[:2] if part.strip())

    def _uses_max_completion_tokens(self) -> bool:
        return self.model.startswith(("gpt-5", "o1", "o3", "o4"))

    def _completion_options(self, max_tokens: int, temperature: float) -> dict:
        if self._uses_max_completion_tokens():
            return {"max_completion_tokens": max(max_tokens, 800)}
        return {"max_tokens": max_tokens, "temperature": temperature}
    
    async def generate_reply(self, prompt: str, system_prompt=None, max_tokens: int = 250, temperature: float = 0.7):
        try:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": self._with_reply_style(system_prompt)})
            messages.append({"role": "user", "content": prompt})
            
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                **self._completion_options(max_tokens, temperature)
            )
            
            reply = (response.choices[0].message.content or "").strip()
            if not reply:
                logger.warning("OpenAI returned an empty reply for model %s", self.model)
                return "Thanks for sharing. Please tell me your requirement, city, and approximate size, and I will guide the next step."
            return self._compact_reply(reply)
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
                **self._completion_options(max_tokens, temperature),
            )

            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"OpenAI image error: {str(e)}")
            return None

