import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional
from src.memory.vector_store import ArgusVectorStore

logger = logging.getLogger(__name__)


class PaperScanner:
    """Scans arXiv and technical journals for high-impact AI & Systems research papers."""

    ARXIV_API_URL = "http://export.arxiv.org/api/query"

    # Core high-signal categories for an AI Systems Engineer
    CORE_CATEGORIES = [
        "cs.DC",  # Distributed, Parallel, and Cluster Computing (Inference engines, clusters)
        "cs.AR",  # Hardware Architecture (GPU architectures, memory systems)
        "cs.LG",  # Machine Learning (Models, training dynamics)
        "cs.AI",  # Artificial Intelligence (LLM architectures, reasoning)
    ]

    def __init__(self, vector_store: Optional[ArgusVectorStore] = None):
        self.vector_store = vector_store or ArgusVectorStore()

    def fetch_recent_papers(
        self,
        keywords: Optional[List[str]] = None,
        max_results: int = 10,
    ) -> List[Dict[str, Any]]:
        """Queries the arXiv API across core systems categories and keywords."""
        cat_query = " OR ".join([f"cat:{cat}" for cat in self.CORE_CATEGORIES])

        if keywords:
            kw_query = " OR ".join([f'all:"{kw}"' for kw in keywords])
            search_query = f"({cat_query}) AND ({kw_query})"
        else:
            search_query = cat_query

        params = {
            "search_query": search_query,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": str(max_results),
        }

        url = f"{self.ARXIV_API_URL}?{urllib.parse.urlencode(params)}"
        logger.info(f"Scanning arXiv query: {search_query[:80]}...")

        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Argus-AI-Radar/1.0"})
            with urllib.request.urlopen(req, timeout=10) as response:
                xml_data = response.read().decode("utf-8")
                return self._parse_arxiv_atom_feed(xml_data)
        except Exception as e:
            logger.error(f"Failed to fetch papers from arXiv API: {e}")
            return []

    def _parse_arxiv_atom_feed(self, xml_text: str) -> List[Dict[str, Any]]:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

        papers = []
        for entry in root.findall("atom:entry", ns):
            arxiv_id_elem = entry.find("atom:id", ns)
            title_elem = entry.find("atom:title", ns)
            summary_elem = entry.find("atom:summary", ns)
            published_elem = entry.find("atom:published", ns)

            raw_id = arxiv_id_elem.text.strip() if arxiv_id_elem is not None else ""
            arxiv_id = raw_id.split("/abs/")[-1] if "/abs/" in raw_id else raw_id

            title = " ".join(title_elem.text.split()) if title_elem is not None else "Untitled"
            summary = " ".join(summary_elem.text.split()) if summary_elem is not None else ""
            published = published_elem.text.strip()[:10] if published_elem is not None else ""

            # Extract authors
            authors = []
            for author in entry.findall("atom:author", ns):
                name_elem = author.find("atom:name", ns)
                if name_elem is not None:
                    authors.append(name_elem.text.strip())

            # Extract categories
            categories = []
            for cat in entry.findall("atom:category", ns):
                term = cat.attrib.get("term")
                if term:
                    categories.append(term)

            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

            papers.append({
                "id": arxiv_id,
                "title": title,
                "summary": summary,
                "authors": authors,
                "published_date": published,
                "categories": categories,
                "url": f"https://arxiv.org/abs/{arxiv_id}",
                "pdf_url": pdf_url,
            })

        return papers

    def scan_and_index(self, keywords: Optional[List[str]] = None, max_results: int = 5) -> List[Dict[str, Any]]:
        """Scans arXiv for new papers, deduplicates, and indexes new discoveries into Qdrant."""
        papers = self.fetch_recent_papers(keywords=keywords, max_results=max_results)
        newly_indexed = []

        for paper in papers:
            paper_id = paper["id"]
            if not self.vector_store.document_exists(paper_id):
                # New paper! Index into Qdrant
                success = self.vector_store.index_document(
                    doc_id=paper_id,
                    title=paper["title"],
                    text=paper["summary"],
                    domain="research_paper",
                    metadata={
                        "authors": paper["authors"][:4],
                        "published_date": paper["published_date"],
                        "categories": paper["categories"],
                        "url": paper["url"],
                        "pdf_url": paper["pdf_url"],
                    },
                )
                if success:
                    newly_indexed.append(paper)
                    logger.info(f"✨ Indexed new paper into Qdrant: [{paper_id}] {paper['title'][:60]}...")

        return newly_indexed
