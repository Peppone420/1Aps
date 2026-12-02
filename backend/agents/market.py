import urllib.parse, time
from .base import Agent
from ..core import db, http

KEYWORDS = ["notion template", "digital product revenue", "micro saas revenue", "side project income", "gumroad"]

class MarketResearchAgent(Agent):
    """Raccoglie segnali da Hacker News (API pubblica, senza chiave). Sono idee grezze da valutare, non opportunita' validate."""
    name = "market"
    interval_min = 1440

    def __init__(self, fetch=None):
        self.fetch = fetch or http.get_json

    def run(self, conn):
        since = int(time.time()) - 30 * 86400
        new = 0
        for kw in KEYWORDS:
            q = urllib.parse.urlencode({"query": kw, "tags": "story", "hitsPerPage": 10,
                                        "numericFilters": f"created_at_i>{since},points>20"})
            data = self.fetch("https://hn.algolia.com/api/v1/search?" + q)
            for h in data.get("hits", []):
                url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
                cur = conn.execute("INSERT OR IGNORE INTO opportunities(ts,source,keyword,title,url,points) VALUES(?,?,?,?,?,?)",
                                   (db.now(), "hackernews", kw, h.get("title"), url, h.get("points") or 0))
                new += cur.rowcount
        conn.commit()
        db.log(conn, self.name, "info", f"{new} nuovi segnali raccolti da {len(KEYWORDS)} ricerche")
        return {"new": new}
