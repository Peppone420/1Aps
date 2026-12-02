import json, urllib.request

def get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "aps-bot/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())
