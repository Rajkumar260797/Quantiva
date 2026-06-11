"""
Ollama Service - for Bioman Sales Agent
"""
import aiohttp
import logging
from typing import Optional
import asyncio

logger = logging.getLogger(__name__)

class OllamaService:
    """
    Service to interact with Ollama LLM API
    """
    
    def __init__(self, 
                 base_url: str = "http://13.201.94.42:11434", 
                 model: str = "qwen2.5:0.5b"):
        """
        Initialize Ollama Service
        
        Args:
            base_url: Ollama server URL
            model: Model name
        """
        self.base_url = base_url.rstrip('/')
        self.api_endpoint = f"{self.base_url}/api/generate"
        self.model = model
        self.timeout = 300
        
        logger.info(f"OllamaService: {self.model} @ {self.base_url}")
    
    async def generate_reply(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        max_tokens: int = 100,
        temperature: float = 0.7
    ) -> str:
        """
        Generate AI response using Ollama
        """
        try:
            # Include system_prompt with user prompt
            if system_prompt:
                full_prompt = f"{system_prompt}\n\nUser: {prompt}\n\nAssistant:"
            else:
                full_prompt = prompt
            
            # Prepare Ollama API payload
            payload = {
                "model": self.model,
                "prompt": full_prompt,
                "stream": False,
                "temperature": temperature,
                "num_predict": max_tokens,
                "top_p": 0.9,
                "top_k": 40,
            }
            
            logger.info(f"Ollama: {self.model}, prompt_len={len(full_prompt)}")
            
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.api_endpoint,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self.timeout)
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        logger.error(f"Ollama error {response.status}: {error_text}")
                        return "Error connecting to AI service. Try again."
                    
                    result = await response.json()
                    generated_text = result.get("response", "").strip()
                    
                    logger.info(f"Response: {len(generated_text)} chars")
                    return generated_text
        
        except asyncio.TimeoutError:
            logger.error(f"Ollama timeout after {self.timeout}s")
            return "Response too slow. Try again."
        
        except Exception as e:
            logger.error(f"Ollama error: {str(e)}")
            return "Error. Try again."
    
    def set_model(self, model_name: str):
        """Change model"""
        self.model = model_name
        logger.info(f"Model changed to: {self.model}")