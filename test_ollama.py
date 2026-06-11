import asyncio
from app.services.ollama_service import OllamaService

# Initialize service
service = OllamaService(
    base_url="http://localhost:11434",
    model="qwen2.5:0.5b"  # Use qwen2.5 for 2GB server
)

# Test function
async def test():
    response = await service.generate_reply(
        prompt="What is a sewage treatment plant?",
        system_prompt="You are a sales agent.",
        max_tokens=100,
        temperature=0.7
    )
    print("Response:", response)

# Run test
if __name__ == "__main__":
    asyncio.run(test())