import json
import urllib.error
import urllib.request


def get_json(url, timeout=20):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "aps-bot/1.1",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} su {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Errore di rete su {url}: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Risposta non JSON valida da {url}") from exc
