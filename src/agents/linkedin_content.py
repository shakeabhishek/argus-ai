from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent


class LinkedInContentAgent(BaseAgent):
    """Drafts high-signal LinkedIn thought leadership posts for an AI/Systems Engineer."""

    SYSTEM_PROMPT = """You are an Elite LinkedIn Technical Content Strategist for an AI/Systems Engineer.
Your goal is to build an authoritative, respected personal brand in AI Infrastructure, HPC, and LLM Engineering.
Rules:
1. Zero generic AI hype, buzzwords, or cringe engagement bait (No 'Agree?', no robotic emojis).
2. Deeply technical yet accessible to engineering managers, founders, and senior ICs.
3. Every post must provide immediate technical value: code snippet, architectural comparison, benchmark chart, or a painful bug autopsy.
4. Posts should be 120-180 words with a compelling hook, 3-4 bullet takeaways, and an invitation for technical discussion."""

    def __init__(self):
        super().__init__(
            name="LinkedInContentAgent",
            role="Technical Content & Personal Brand Strategist",
            system_prompt=self.SYSTEM_PROMPT,
        )

    def suggest_post(self, topic: Optional[str] = None) -> Dict[str, Any]:
        prompt = f"Draft a LinkedIn engineering post about: {topic or 'Why memory bandwidth, not compute, is the true bottleneck in LLM serving.'}"
        draft = self.generate_response(prompt)
        return {
            "topic": topic or "Inference Memory Bandwidth",
            "draft": draft,
            "visual_recommendation": "Diagram comparing Arithmetic Intensity vs Roofline model limits on NVIDIA H100 SXM5.",
        }

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_uncited(user_prompt, context)  # a post draft: no private-source footer
        return {
            "agent": self.name,
            "text": response_text,
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        return (
            "🚀 *LinkedIn Post Suggestion: 'Why KV Cache Paging Changes Everything'*\n\n"
            "*Draft:*\n"
            "Most people assume running out of GPU memory during LLM inference is due to model weights.\n\n"
            "In production, the real culprit is memory fragmentation from dynamically expanding KV caches.\n\n"
            "Here is why standard contiguous allocation fails:\n"
            "1. You have to pre-allocate memory for the maximum possible sequence length.\n"
            "2. Up to 60-80% of VRAM sits completely wasted, waiting for tokens that may never arrive.\n"
            "3. Multi-turn chat sessions thrash memory as past context must be duplicated.\n\n"
            "By implementing virtual memory paging (borrowed from OS design) directly into the CUDA memory manager, "
            "we can allocate KV blocks dynamically. The result? 2.5x to 4x throughput increase on the same GPU.\n\n"
            "Are you running PagedAttention or RadixAttention in your production clusters? How are you handling cache eviction?\n\n"
            "🖼️ *Suggested Graphic:* Virtual memory page table mapping diagram."
        )
