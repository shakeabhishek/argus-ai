import logging
import urllib.request
import json
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

class TwitterScanner:
    """Fetches top tweets from AI researchers and trending AI topics using the X API v2."""
    
    # Example high-signal accounts to track:
    TARGET_ACCOUNTS = ["ylecun", "karpathy", "soumithchintala", "hardmaru", "tri_dao"]
    
    def __init__(self, bearer_token: Optional[str] = None):
        self.bearer_token = bearer_token
        self.api_base = "https://api.twitter.com/2"

    def fetch_ai_tweets(self, limit: int = 3) -> List[Dict[str, Any]]:
        if not self.bearer_token:
            logger.warning("No Twitter Bearer Token provided. Skipping Twitter stream.")
            return []
            
        # Example query: fetching recent tweets from a specific list or search
        # Note: Requires Basic Tier API access
        query = " OR ".join(f"from:{acc}" for acc in self.TARGET_ACCOUNTS)
        encoded_query = urllib.parse.quote(f"({query}) -is:retweet")
        url = f"{self.api_base}/tweets/search/recent?query={encoded_query}&tweet.fields=created_at,public_metrics,author_id&expansions=author_id&user.fields=username"
        
        headers = {
            "Authorization": f"Bearer {self.bearer_token}",
            "User-Agent": "Argus-Swarm-TwitterScanner/1.0"
        }
        
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                
                tweets = []
                users = {u["id"]: u["username"] for u in data.get("includes", {}).get("users", [])}
                
                for t in data.get("data", [])[:limit]:
                    username = users.get(t.get("author_id"), "unknown")
                    tweets.append({
                        "source": f"X (@{username})",
                        "title": t.get("text", "").replace("\n", " ")[:150] + "...",
                        "url": f"https://x.com/{username}/status/{t['id']}"
                    })
                return tweets
        except Exception as e:
            logger.error(f"Twitter API fetch failed: {e}")
            return []
