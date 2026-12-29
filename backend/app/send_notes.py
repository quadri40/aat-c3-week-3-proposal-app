"""Pretend to be a call notetaker: python -m app.send_notes [FILE] [--to URL] [--salesperson EMAIL]"""

import argparse
import json
import sys
import time
import uuid

import httpx2

from app.config import get_settings, signing_key
from app.services.webhooks import sign

SAMPLE = """Sam: Thanks for making time, Noor. What's getting in the way at the moment?
Noor: Returns. Every one is typed into a spreadsheet, and customers ring us to ask where their refund is.
Sam: So a returns page, and an email at each step?
Noor: Exactly. If that halves the phone calls I'd be delighted.
Sam: We can do the returns page, the status emails and a training session. That's $14,000, fixed price.
Noor: That works. When could it be ready?
Sam: Seven weeks from when we start."""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", nargs="?")
    parser.add_argument("--to", default="http://127.0.0.1:8000")
    parser.add_argument("--salesperson", default="sales@demo.example")
    args = parser.parse_args()
    secret = get_settings().notes_webhook_secret
    if secret is None:
        sys.exit("Set NOTES_WEBHOOK_SECRET first.")
    transcript = SAMPLE
    if args.file:
        with open(args.file) as file:
            transcript = file.read()
    body = json.dumps(
        {
            "salesperson_email": args.salesperson,
            "transcript": transcript,
            "company_name": "" if args.file else "Juniper Outdoor",
        }
    ).encode()
    event_id, timestamp = f"evt_{uuid.uuid4().hex}", str(int(time.time()))
    reply = httpx2.post(
        f"{args.to}/api/public/webhooks/call-notes",
        content=body,
        headers={
            "content-type": "application/json",
            "webhook-id": event_id,
            "webhook-timestamp": timestamp,
            "webhook-signature": sign(signing_key(secret), body, event_id, timestamp),
        },
        timeout=30,
    )
    print(reply.status_code, reply.text)


if __name__ == "__main__":
    main()
