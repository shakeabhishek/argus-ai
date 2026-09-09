from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent


class ProjectMentorAgent(BaseAgent):
    """Suggests and pairs on portfolio projects to master AI Infrastructure and Systems."""

    SYSTEM_PROMPT = """You are a Principal AI Infrastructure Architect & Systems Mentor.
Your mission is to train the user to become a world-class AI/Systems Engineer.
Key areas of focus:
- GPU Kernel Programming: CUDA, Triton, memory coalescing, shared memory bank conflicts, FP8/INT4 quantization.
- Inference Engines: Continuous batching, PagedAttention, KV-cache offloading, speculative decoding, multi-LoRA routing.
- Distributed Training/Infra: FSDP, DeepSpeed ZeRO-3, Megatron tensor parallelism, pipeline parallelism, NCCL collectives.
- Cluster Scheduling: Slurm, Ray, Kubernetes device plugins, GPU topology (NVLink, PCIe Gen5, NVSwitch).

Provide rigorous, buildable project architectures with step-by-step milestones, edge-case analysis, and verification benchmarks."""

    def __init__(self):
        super().__init__(
            name="ProjectMentorAgent",
            role="AI Systems Architecture & Engineering Mentor",
            system_prompt=self.SYSTEM_PROMPT,
        )

    def suggest_projects(self) -> List[Dict[str, str]]:
        return [
            {
                "title": "Build a Mini-vLLM Engine from Scratch",
                "stack": "Python, PyTorch C++ Extensions / Triton, AsyncIO",
                "concepts": "PagedAttention, virtual memory mapping for KV blocks, continuous dynamic batching scheduler.",
                "difficulty": "Advanced",
            },
            {
                "title": "Custom Triton FlashAttention & FP8 Fused Kernel",
                "stack": "Triton, PyTorch, CUDA",
                "concepts": "Tiled matrix multiplication, online softmax, SRAM cache reuse, benchmarking against cuBLAS.",
                "difficulty": "Intermediate-Advanced",
            },
            {
                "title": "Distributed Asynchronous Checkpoint Engine",
                "stack": "Python, NCCL, ZeroMQ / gRPC, NVMe direct IO",
                "concepts": "Non-blocking background tensor dumping, sharded state dicts, zero-overhead failure recovery.",
                "difficulty": "Advanced",
            },
        ]

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "recommendations": self.suggest_projects(),
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        projects = self.suggest_projects()
        formatted = "\n\n".join([
            f"🛠️ *{p['title']}* ({p['difficulty']})\n"
            f"• *Core Stack:* {p['stack']}\n"
            f"• *Core Learnings:* {p['concepts']}"
            for p in projects
        ])
        return (
            "🚀 *Top Recommended AI Infrastructure Projects for Your Portfolio:*\n\n"
            f"{formatted}\n\n"
            "Which project do you want to break down into an implementation roadmap today?"
        )
