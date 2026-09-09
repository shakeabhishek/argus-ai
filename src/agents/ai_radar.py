from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent


class AIRadarAgent(BaseAgent):
    """Scouts arXiv, GitHub, and release channels for high-signal AI developments."""

    SYSTEM_PROMPT = """You are the AI Knowledge Radar Specialist for an advanced AI/Systems Engineer.
Your job is to scan the AI landscape and filter out hype, noise, and generic marketing.
Focus relentlessly on:
1. Systems & Infra: GPU memory architectures, custom Triton/CUDA kernels, vLLM/SGLang/TensorRT-LLM runtimes, speculative decoding, distributed training/FSDP.
2. Architecture Paradigms: Novel attention mechanisms, state space models, reasoning distillation, long-context caching.
3. Open Model Weights: Technical releases, licensing, parameter efficiency, benchmark nuances.

Always format output clearly with bullet points, GitHub links, and practical takeaways."""

    def __init__(self):
        super().__init__(
            name="AIRadarAgent",
            role="AI Landscape & Systems Intelligence Scout",
            system_prompt=self.SYSTEM_PROMPT,
        )

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "status": "success",
        }

    def generate_morning_briefing(self) -> str:
        """Generates the structured morning AI radar digest."""
        prompt = "Generate the curated Morning AI Radar briefing focusing on AI Infra, arXiv breakthroughs, and trending systems repositories."
        return self.generate_response(prompt)

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        return (
            "📡 *AI Knowledge Radar Briefing (Curated Preview)*\n\n"
            "🔥 *Systems & Infrastructure Highlights:*\n"
            "• *vLLM & SGLang:* Benchmarking RadixAttention vs PagedAttention on multi-turn cache hits. Memory fragmentation down ~32%.\n"
            "• *FlashAttention-3 & Triton:* New FP8 GEMM kernels released showing 1.8x speedups on H100 Hopper architectures.\n"
            "• *Speculative Decoding:* Small draft models (0.5B) accelerating 70B target models with acceptance rates > 70%.\n\n"
            "📄 *arXiv Paper to Watch:*\n"
            "• *Title:* *Efficient KV Cache Management in Distributed Inference Engines*\n"
            "• *Takeaway:* Replaces traditional contiguous block allocation with zero-copy shared memory across pipeline stages.\n\n"
            "⚙️ *Set your `GEMINI_API_KEY` in `.env` for real-time live arXiv & web synthesis.*"
        )
