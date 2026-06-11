import google.generativeai as genai
import logging
from typing import Optional

logger = logging.getLogger(__name__)

class GeminiService:
    def __init__(self, api_key: str, model: str = "gemini-1.5-flash"):
        genai.configure(api_key=api_key)
        self.model_name = model
        self.model = genai.GenerativeModel(model)
        logger.info(f"GeminiService initialized: {model}")
    
    async def generate_reply(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        max_tokens: int = 250,
        temperature: float = 0.7
    ) -> str:
        try:
            if system_prompt:
                full_prompt = f"{system_prompt}\n\nUser: {prompt}\n\nAssistant:"
            else:
                full_prompt = prompt
            
            logger.info(f"[Gemini] Generating response, prompt_len={len(full_prompt)}")
            
            response = self.model.generate_content(
                full_prompt,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=max_tokens,
                    temperature=temperature,
                )
            )
            
            generated_text = response.text.strip()
            logger.info(f"[Gemini] Response: {len(generated_text)} chars")
            return generated_text
        
        except Exception as e:
            logger.error(f"[Gemini] Error: {str(e)}")
            return "Error generating response. Try again."