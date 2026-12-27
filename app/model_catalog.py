SUPPORTED_MODELS = {
    "deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash",
    "qwen-3.7-flash": "qwen/qwen3.7-flash",
    "mimo-v2.5": "xiaomi/mimo-v2.5",
    "nemotron-3-ultra-free": "nvidia/nemotron-3-ultra-550b-a55b:free",
    "ling-3.0-flash-free": "inclusionai/ling-3.0-flash:free",
    "openai-gpt-5.6-luna": "openai/gpt-5.6-luna",
    "openai-gpt-oss-120b": "openai/gpt-oss-120b",
    "muse-spark-1.2-contributor": "meta/muse-spark-1.2-contributor",
    "gemma-4-31b-it": "google/gemma-4-31b-it",
    "z-ai-glm-5.3-flash": "z-ai/glm-5.3-flash",
    "openai-gpt-6-luna": "openai/gpt-6-luna",
    "deepseek-v4.1-flash-1017": "deepseek/deepseek-v4.1-flash-1017",
    "typesafe-jev-1.13": "typesafe/jev-1.13",
    "qwen-3.8-27b": "qwen/qwen3.8-27b",
}

# Kept apart from SUPPORTED_MODELS because these cannot chat: /invoke accepts only
# the aliases above, and /embeddings accepts only the aliases below.
EMBEDDING_MODELS = {
    "openai-text-embedding-3-small": "openai/text-embedding-3-small",
    "openai-text-embedding-3-large": "openai/text-embedding-3-large",
}
