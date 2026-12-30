"""Bounded, attribution-preserving research from English Wikipedia's public API."""
from urllib.parse import urlsplit
import json
from integrations.youtube_research_sources import _request, SourceIntegrationError

API = "https://en.wikipedia.org/w/api.php"
LICENSE = "CC BY-SA 4.0 (Wikipedia text, unless otherwise noted)"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"


def make_wikipedia_research(request_fn, *, search_query=None):
    """Return paired discovery/extraction functions sharing one API response cache."""
    if not callable(request_fn):
        raise SourceIntegrationError("An HTTP transport is required.")
    if search_query is not None and (not isinstance(search_query, str) or not 1 <= len(search_query.strip()) <= 250):
        raise SourceIntegrationError("Invalid research search query.")
    cache = {}

    def discover(topic, max_results=5):
        if not isinstance(topic, str) or not topic.strip():
            return []
        if type(max_results) is not int or not 1 <= max_results <= 5:
            raise SourceIntegrationError("max_results must be from 1 to 5.")
        query = (search_query or topic).strip()[:250]
        response = _request(request_fn, API, params={
            "action": "query", "generator": "search", "gsrsearch": query,
            "gsrnamespace": 0, "gsrlimit": max_results, "prop": "extracts|info|pageprops",
            "explaintext": 1, "exintro": 1, "exlimit": max_results,
            "ppprop": "disambiguation", "format": "json", "formatversion": 2,
        })
        if response is None:
            raise SourceIntegrationError("Wikipedia discovery failed: HTTP error.")
        try:
            data = json.loads(response.text)
        except (ValueError, TypeError) as exc:
            raise SourceIntegrationError("Wikipedia discovery failed: invalid JSON.") from exc
        if not isinstance(data, dict) or "error" in data:
            raise SourceIntegrationError("Wikipedia discovery failed: API error.")
        pages = data.get("query", {}).get("pages", [])
        if isinstance(pages, dict):
            pages = list(pages.values())
        if not isinstance(pages, list):
            raise SourceIntegrationError("Wikipedia returned invalid pages.")
        cache.clear()
        results = []
        for page in sorted((p for p in pages if isinstance(p, dict)), key=lambda p: p.get("index", 999)):
            pid, rev, title, text = (page.get(k) for k in ("pageid", "lastrevid", "title", "extract"))
            if (type(pid) is not int or pid < 1 or type(rev) is not int or rev < 1
                    or not isinstance(title, str) or not title.strip() or not isinstance(text, str)
                    or "disambiguation" in (page.get("pageprops") or {})):
                continue
            url = "https://en.wikipedia.org/?curid=" + str(pid)
            attribution = "https://en.wikipedia.org/w/index.php?oldid=" + str(rev)
            record = {"title": title[:300], "url": url, "domain": "en.wikipedia.org",
                      "search_provider": "wikipedia", "evidence_status": "unverified",
                      "published_date": None, "page_id": pid, "revision_id": rev,
                      "attribution_url": attribution, "license": LICENSE,
                      "license_url": LICENSE_URL, "search_query": query}
            if url in cache:
                continue
            cache[url] = (record, text[:8000].strip())
            results.append(record)
        # Prefer pages with usable extracts while preserving search rank within each group.
        results.sort(key=lambda r: len(cache[r["url"]][1]) < 200)
        if not results:
            raise SourceIntegrationError("Wikipedia discovery failed: no usable pages.")
        return results

    def extract(source):
        url = source.get("url", "") if isinstance(source, dict) else ""
        result = {"source_url": url, "page_title": "", "published_date": None,
                  "extracted_text": "", "content_length": 0, "fetch_status": "invalid_url",
                  "evidence_status": "not_usable"}
        if url not in cache or source != cache[url][0]:
            return result
        record, text = cache[url]
        result.update(page_title=record["title"], extracted_text=text, content_length=len(text),
                      fetch_status="content_extracted" if len(text) >= 200 else "insufficient_content",
                      evidence_status="extracted_unverified" if len(text) >= 200 else "not_usable",
                      attribution_url=record["attribution_url"], license=LICENSE, license_url=LICENSE_URL)
        return result

    return discover, extract
