import json
import urllib.error
import urllib.request


def _request(url, accept, timeout=20, user_agent="aps-bot/1.1"):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": accept,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} su {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Errore di rete su {url}: {exc.reason}") from exc


def get_json(url, timeout=20, user_agent="aps-bot/1.1"):
    raw = _request(url, "application/json", timeout=timeout, user_agent=user_agent)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Risposta non JSON valida da {url}") from exc


def get_text(url, timeout=20, user_agent="aps-bot/1.1"):
    """Read public HTML with a descriptive User-Agent; no browser/session bypass."""
    return _request(url, "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                    timeout=timeout, user_agent=user_agent)
