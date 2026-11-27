"""Send one synthetic event, then verify readback."""
import argparse
import json
import ssl
from urllib.request import Request, urlopen
from uuid import uuid4


def verify(relay, console, ca=None, event_id=None):
    event_id = event_id or f"beacon-{uuid4().hex}"
    context = ssl.create_default_context(cafile=ca) if ca else None
    request = Request(
        f"{relay}/events", data=json.dumps({"id": event_id}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        sent = json.load(response)
    with urlopen(f"{console}/readyz", context=context, timeout=10) as response:
        if json.load(response).get("status") != "ready":
            raise RuntimeError("database readiness failed")
    with urlopen(f"{console}/events/{event_id}", context=context, timeout=10) as response:
        saved = json.load(response)
    if sent.get("id") != event_id or saved.get("id") != event_id or not saved.get("received_at"):
        raise RuntimeError("event readback did not match")
    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relay", required=True)
    parser.add_argument("--console", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--event-id")
    args = parser.parse_args()
    print(json.dumps(verify(args.relay, args.console, args.ca, args.event_id)))
