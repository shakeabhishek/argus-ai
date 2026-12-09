import logging
from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent
from src.services.github_scanner import GitHubScanner
from src.services.paper_scanner import PaperScanner
from src.services.news_scanner import NewsScanner
from src.services.twitter_scanner import TwitterScanner

logger = logging.getLogger(__name__)


class AIRadarAgent(BaseAgent):
    """Scouts arXiv research papers, GitHub framework releases, and systems breakthroughs."""

    SYSTEM_PROMPT = """You are the AI Knowledge Radar Specialist for an advanced AI/Systems Engineer.
Your job is to scan the AI landscape and filter out hype, noise, and generic marketing.
Focus relentlessly on:
1. Systems & Infra: GPU memory architectures, custom Triton/CUDA kernels, vLLM/SGLang/TensorRT-LLM runtimes, speculative decoding, distributed training/FSDP.
2. Architecture Paradigms: Novel attention mechanisms, state space models, reasoning distillation, long-context caching.
3. Open Model Weights & Code: Technical releases, licensing, parameter efficiency, benchmark nuances.

Always format output clearly with bullet points, arXiv/GitHub links, and practical systems takeaways."""

    def __init__(
        self,
        paper_scanner: Optional[PaperScanner] = None,
        github_scanner: Optional[GitHubScanner] = None,
        news_scanner: Optional[NewsScanner] = None,
        twitter_scanner: Optional[TwitterScanner] = None,
    ):
        super().__init__(
            name="AIRadarAgent",
            role="AI Landscape & Systems Intelligence Scout",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.paper_scanner = paper_scanner or PaperScanner()
        self.github_scanner = github_scanner or GitHubScanner()
        self.news_scanner = news_scanner or NewsScanner()
        
        # Initialize Twitter Scanner (requires TWITTER_BEARER_TOKEN in environment or credentials)
        import os
        from config import config
        tw_token = os.getenv("TWITTER_BEARER_TOKEN")
        self.twitter_scanner = twitter_scanner or TwitterScanner(bearer_token=tw_token)

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p_lower = user_prompt.lower()

        # Case 1: GitHub Framework Releases & Open Source Repos
        if any(w in p_lower for w in ["github", "release", "framework", "vllm", "sglang", "triton", "flash-attention", "trending"]):
            releases = self.github_scanner.fetch_latest_releases()
            trending = self.github_scanner.fetch_trending_systems_repos(limit=3)

            rel_lines = "\n".join([
                f"• *<{r['html_url']}|{r['name']}>* (`{r['published_at']}`)\n"
                f"  Takeaway: {r['summary']}"
                for r in releases[:3]
            ])

            trend_lines = "\n".join([
                f"• *<{t['url']}|{t['name']}>* (⭐ {t['stars']:,}) [{t['language']}]\n"
                f"  _{t['description']}_"
                for t in trending
            ])

            text = (
                "🐙 *Latest AI Systems Releases & Trending Repos:*\n\n"
                f"🔥 *Framework Releases:*\n{rel_lines}\n\n"
                f"⭐ *Trending High-Performance AI Repos:*\n{trend_lines}"
            )
            return {"agent": self.name, "text": text, "releases": releases, "trending": trending}

        # Case 2: Research Papers (arXiv)
        if any(w in p_lower for w in ["paper", "arxiv", "journal", "research"]):
            new_papers = self.paper_scanner.scan_and_index(max_results=5)
            if new_papers:
                paper_items = "\n".join([
                    f"• *<{p['url']}|{p['title']}>*\n"
                    f"  _Authors: {', '.join(p['authors'][:2])}_ | Categories: `{', '.join(p['categories'][:2])}`\n"
                    f"  Takeaway: {p['summary'][:200]}..."
                    for p in new_papers[:3]
                ])
                text = f"📡 *Latest Research Papers Scanned & Indexed into Qdrant:*\n\n{paper_items}"
                return {"agent": self.name, "text": text, "papers": new_papers}

        # Case 3: News / Twitter / Community Updates
        if any(w in p_lower for w in ["news", "twitter", "community", "reddit", "breaking"]):
            live_news = self.news_scanner.fetch_latest_news(limit_per_feed=4)
            tw_news = self.twitter_scanner.fetch_ai_tweets(limit=3) if hasattr(self, 'twitter_scanner') else []
            
            combined_news = live_news + tw_news
            if combined_news:
                news_lines = "\n".join([
                    f"• *<{n['url']}|{n['title']}>* (_{n['source']}_)"
                    for n in combined_news
                ])
                text = f"📰 *Latest Breaking AI News from Top Communities & Twitter:*\n\n{news_lines}"
                return {"agent": self.name, "text": text, "news": combined_news}

        # Default: General Radar response, grounded in indexed papers when any are relevant
        context = context if context is not None else {}
        try:
            hits = self.paper_scanner.vector_store.search(user_prompt, domain="research_paper", limit=4)
        except Exception as e:
            logger.warning(f"Paper search failed: {e}")
            hits = []
        paper_sources = []
        for h in hits:
            pl = h.get("payload", {})
            if h.get("score", 0.0) < 0.6 or not pl.get("text"):
                continue
            meta = ", ".join(x for x in [", ".join((pl.get("authors") or [])[:2]), str(pl.get("published_date") or "")[:10]] if x)
            paper_sources.append({
                "label": f"{pl.get('title', 'Paper')}" + (f" ({meta})" if meta else ""),
                "text": pl["text"][:1200],
                "url": pl.get("url") or pl.get("pdf_url") or "",
                "kind": "paper",
            })
        if paper_sources:
            context["_sources"] = paper_sources + [s for s in (context.get("_sources") or []) if s.get("kind") != "paper"]
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "status": "success",
        }

    def _gather_candidates(self) -> List[Dict[str, Any]]:
        """Collects raw candidate items from every source, tagged with a stable dedup key."""
        from src.services.hn_scanner import HackerNewsScanner
        candidates: List[Dict[str, Any]] = []

        try:
            for s in HackerNewsScanner().fetch_ai_stories(hours=72, min_points=50, limit=20):
                candidates.append({**s, "kind": "news", "key": s["url"]})
        except Exception as e:
            logger.warning(f"HN fetch failed: {e}")

        try:
            for n in self.news_scanner.fetch_latest_news(limit_per_feed=6):
                candidates.append({**n, "kind": "news", "key": n["url"]})
        except Exception as e:
            logger.warning(f"Reddit fetch failed: {e}")

        try:
            for t in self.twitter_scanner.fetch_ai_tweets(limit=5):
                candidates.append({**t, "kind": "news", "key": t.get("url", t.get("title", ""))})
        except Exception:
            pass

        try:
            for p in self.paper_scanner.fetch_recent_papers(max_results=15):
                candidates.append({
                    "kind": "paper", "source": "arXiv", "title": p["title"], "url": p["url"],
                    "summary": (p.get("summary") or "")[:400], "key": p["url"],
                })
        except Exception as e:
            logger.warning(f"arXiv fetch failed: {e}")

        try:
            for r in self.github_scanner.fetch_latest_releases():
                tag = r.get("tag") or r.get("name", "")
                candidates.append({
                    "kind": "release", "source": "GitHub", "title": f"{r.get('repo', r.get('name'))} {tag}",
                    "url": r.get("html_url", ""), "summary": (r.get("summary") or "")[:400],
                    "key": f"release:{r.get('repo', r.get('name'))}:{tag}",
                })
        except Exception as e:
            logger.warning(f"GitHub fetch failed: {e}")

        return candidates

    def generate_morning_briefing(self) -> str:
        """Builds a deduplicated, LLM-curated digest of genuinely new AI developments."""
        from src.services.hn_scanner import RadarSeenStore
        store = RadarSeenStore()

        fresh, keys_in_batch = [], set()
        for c in self._gather_candidates():
            k = c.get("key")
            if not k or store.is_seen(k) or k in keys_in_batch:
                continue
            keys_in_batch.add(k)
            fresh.append(c)

        if not fresh:
            return "*AI Radar*\n\nNothing new since the last digest. All recent items were already covered."

        selected = self._curate_with_llm(fresh) if self._client else None
        if selected is None:
            selected = self._curate_fallback(fresh)

        store.mark([s["key"] for s in selected if s.get("key")])

        sections = {"news": [], "paper": [], "release": []}
        for s in selected:
            line = f"• <{s['url']}|{s['title']}> ({s.get('source', '')})"
            if s.get("why"):
                line += f"\n   {s['why']}"
            sections.setdefault(s.get("kind", "news"), []).append(line)

        parts = ["*AI Radar*"]
        if sections["news"]:
            parts.append("*Top Stories*\n" + "\n".join(sections["news"]))
        if sections["paper"]:
            parts.append("*Papers Worth Reading*\n" + "\n".join(sections["paper"]))
        if sections["release"]:
            parts.append("*Notable Releases*\n" + "\n".join(sections["release"]))
        return "\n\n".join(parts)

    def _curate_with_llm(self, fresh: List[Dict[str, Any]]):
        """Asks the LLM to pick the most important items and explain why each matters."""
        import json as _json
        import re as _re
        listing = "\n".join(
            f"[{i}] ({c['kind']}, {c.get('source', '')}) {c['title']}"
            + (f" | {c['summary'][:200]}" if c.get("summary") else "")
            + (f" | {c['points']} pts" if c.get("points") else "")
            for i, c in enumerate(fresh[:60])
        )
        prompt = (
            "You are curating a tech news digest for an engineer/MBA student interested in AI.\n"
            "From the candidates below pick the 6-9 most important, genuinely newsworthy items. "
            "Prefer major model/product launches, significant industry moves, and impactful research. "
            "Skip memes, personal anecdotes, hardware build posts, questions, and minor point releases. "
            "Include at most 2 papers and at most 1 release. Never pick two items covering the same story.\n"
            "Return ONLY a JSON array like [{\"i\": 3, \"why\": \"one concise sentence on why it matters\"}].\n\n"
            f"{listing}"
        )
        try:
            raw = self.generate_response(prompt)
            m = _re.search(r"\[.*\]", raw, _re.S)
            picks = _json.loads(m.group(0)) if m else []
            out = []
            for p in picks:
                idx = int(p.get("i", -1))
                if 0 <= idx < len(fresh):
                    out.append({**fresh[idx], "why": (p.get("why") or "").strip()})
            return out or None
        except Exception as e:
            logger.warning(f"LLM curation failed, using fallback: {e}")
            return None

    def _curate_fallback(self, fresh: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        news = sorted([c for c in fresh if c["kind"] == "news"], key=lambda c: c.get("points", 0), reverse=True)[:6]
        papers = [c for c in fresh if c["kind"] == "paper"][:2]
        releases = [c for c in fresh if c["kind"] == "release"][:1]
        return news + papers + releases

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        return self.generate_morning_briefing()
