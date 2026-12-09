import json
import logging
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class GitHubScanner:
    """Scans and monitors top open-source AI infrastructure repositories and release channels.
    
    Monitors:
    - vllm-project/vllm
    - sgl-project/sglang
    - triton-lang/triton
    - Dao-AILab/flash-attention
    - Trending CUDA / LLM Inference repositories
    """

    CORE_REPOSITORIES = [
        "vllm-project/vllm",
        "sgl-project/sglang",
        "triton-lang/triton",
        "Dao-AILab/flash-attention",
    ]

    GITHUB_API_BASE = "https://api.github.com"

    def __init__(self, github_token: Optional[str] = None):
        self.github_token = github_token

    def _request(self, endpoint: str) -> Optional[Any]:
        url = f"{self.GITHUB_API_BASE}{endpoint}"
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Argus-AI-Swarm-Radar/1.0",
        }
        if self.github_token:
            headers["Authorization"] = f"token {self.github_token}"

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as e:
            logger.debug(f"GitHub API request failed on {endpoint}: {e}")
            return None

    def fetch_latest_releases(self) -> List[Dict[str, Any]]:
        """Queries the GitHub API for the latest releases across core systems repositories."""
        releases = []

        for repo in self.CORE_REPOSITORIES:
            data = self._request(f"/repos/{repo}/releases/latest")
            if data and "tag_name" in data:
                body_clean = " ".join((data.get("body") or "").split())[:200]
                releases.append({
                    "repo": repo,
                    "tag": data.get("tag_name"),
                    "name": data.get("name") or data.get("tag_name"),
                    "published_at": (data.get("published_at") or "")[:10],
                    "html_url": data.get("html_url"),
                    "summary": body_clean or "Maintenance and performance improvements.",
                })

        if not releases:
            logger.warning("GitHub release scan returned nothing (API unreachable or rate-limited).")
        return releases

    def fetch_trending_systems_repos(self, limit: int = 3) -> List[Dict[str, Any]]:
        """Finds trending AI infrastructure and high-performance inference repositories."""
        endpoint = "/search/repositories?q=topic:llm-inference+OR+topic:cuda+OR+topic:triton&sort=stars&order=desc&per_page=5"
        data = self._request(endpoint)

        if data and "items" in data:
            repos = []
            for item in data["items"][:limit]:
                repos.append({
                    "name": item.get("full_name"),
                    "stars": item.get("stargazers_count", 0),
                    "description": item.get("description", ""),
                    "url": item.get("html_url"),
                    "language": item.get("language", "Python/C++"),
                })
            if repos:
                return repos

        logger.warning("GitHub trending search returned nothing (API unreachable or rate-limited).")
        return []
