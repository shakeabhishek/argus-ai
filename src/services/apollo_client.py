import json
import logging
import urllib.request
from typing import Any, Dict, List, Optional
from config import config

logger = logging.getLogger(__name__)


class ApolloClient:
    """Client for Apollo People Search API.
    
    Discovers engineering leadership leads (VPs, Heads of ML Systems, Inference Leads)
    across Tier-1 AI infrastructure companies.
    """

    APOLLO_API_URL = "https://api.apollo.io/v1/mixed_people/search"

    TARGET_TITLES = [
        "VP of Infrastructure",
        "Head of Machine Learning Systems",
        "Inference Engineering Manager",
        "Director of AI Infrastructure",
        "Staff AI Systems Engineer",
    ]

    TARGET_COMPANIES = [
        "Scale AI",
        "Modal",
        "Together AI",
        "CoreWeave",
        "NVIDIA",
        "Anyscale",
        "Lambda Labs",
    ]

    def __init__(self, api_key: Optional[str] = None):
        self.last_error: str = ""
        self.api_key = api_key if api_key is not None else config.APOLLO_API_KEY

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("your_"))

    def search_leads(
        self,
        titles: Optional[List[str]] = None,
        companies: Optional[List[str]] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """Searches for verified engineering leadership leads on Apollo."""
        target_titles = titles or self.TARGET_TITLES
        target_companies = companies or self.TARGET_COMPANIES

        if self.is_configured:
            payload = {
                "api_key": self.api_key,
                "q_organization_domains": [c.lower().replace(" ", "") + ".com" for c in target_companies],
                "person_titles": target_titles,
                "page": 1,
                "per_page": limit,
            }

            try:
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    self.APOLLO_API_URL,
                    data=data,
                    headers={"Content-Type": "application/json", "Cache-Control": "no-cache"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=12) as response:
                    res = json.loads(response.read().decode("utf-8"))
                    people = res.get("people", [])
                    leads = []
                    for p in people:
                        first = p.get("first_name", "")
                        last = p.get("last_name", "")
                        leads.append({
                            "name": f"{first} {last}".strip() or "Engineering Leader",
                            "company": p.get("organization", {}).get("name") or "AI Infrastructure Co",
                            "role": p.get("title", "Head of AI Infrastructure"),
                            "email": p.get("email", ""),
                            "linkedin_url": p.get("linkedin_url", ""),
                            "tech_stack": p.get("organization", {}).get("keywords", []),
                            "notes": f"Discovered via Apollo Search ({p.get('title')})",
                        })
                    if leads:
                        return leads
            except Exception as e:
                self.last_error = f"Apollo API request failed: {e}"
                logger.warning(self.last_error)
                return []
            self.last_error = "Apollo returned no people for these titles/companies."
            return []

        # No fabricated leads: invented people with real-company emails must never reach the tracker.
        self.last_error = "APOLLO_API_KEY is not configured."
        logger.warning(f"Apollo lead search skipped: {self.last_error}")
        return []
