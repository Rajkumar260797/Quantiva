import asyncio
from app.services.ollama_service import OllamaService

async def test():
    # Initialize with qwen2.5 (small, fast)
    service = OllamaService(
        base_url="http://localhost:11434",
        model="qwen2.5:0.5b"
    )
    
    # SIMPLE test - no system prompt
    print("Testing Ollama...")
    print("-" * 50)
    
    response = await service.generate_reply(
        prompt="Hello, how are you?",
        max_tokens=50,  # Keep it short
        temperature=0.7
    )
    
    print(f"Response: {response}")
    print("-" * 50)
    print("? Success!")

if __name__ == "__main__":
    asyncio.run(test())