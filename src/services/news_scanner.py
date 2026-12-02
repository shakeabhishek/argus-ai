import logging
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

class NewsScanner:
    """Scans RSS feeds from top AI communities (Reddit, etc.) for breaking news."""
    
    FEEDS = [
        {"name": "LocalLLaMA", "url": "https://www.reddit.com/r/LocalLLaMA/top.rss?t=day"},
        {"name": "MachineLearning", "url": "https://www.reddit.com/r/MachineLearning/top.rss?t=day"},
        {"name": "singularity", "url": "https://www.reddit.com/r/singularity/top.rss?t=day"},
        {"name": "OpenAI", "url": "https://www.reddit.com/r/OpenAI/top.rss?t=day"},
    ]
    
    def fetch_latest_news(self, limit_per_feed: int = 3) -> List[Dict[str, Any]]:
        news = []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        import time as _t
        for i, feed in enumerate(self.FEEDS):
            if i:
                _t.sleep(5.0)  # Reddit 429s on back-to-back unauthenticated requests
            try:
                req = urllib.request.Request(feed["url"], headers=headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    tree = ET.fromstring(resp.read())
                    entries = tree.findall("{http://www.w3.org/2005/Atom}entry")
                    for entry in entries[:limit_per_feed]:
                        title = entry.find("{http://www.w3.org/2005/Atom}title").text
                        link = entry.find("{http://www.w3.org/2005/Atom}link").attrib["href"]
                        # Filter out pinned megathreads if possible
                        if "Megathread" in title or "Weekly" in title:
                            continue
                        news.append({
                            "source": feed["name"],
                            "title": title,
                            "url": link
                        })
            except Exception as e:
                logger.warning(f"Failed to fetch feed {feed['name']}: {e}")
                
        return news
