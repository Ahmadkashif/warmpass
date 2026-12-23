"""The real phone company. NOT TESTED: no account exists, and nothing here has ever answered a call.

What it is: the webhook that returns TwiML, the check of Twilio's signature,
and the two REST calls the warm transfer needs, in the same shape as the fake
carrier. It stays off unless the owner sets four values and passes a flag.
Why it exists in a voice agent: the gap between a local demo and a phone
number is small in code and large in duties. The checklist is the honest part.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import urllib.parse
import urllib.request

from p18_phoneagent.handoff import stream_twiml

NEEDS = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER", "PUBLIC_HOST")
API = "https://api.twilio.com/2010-04-01/Accounts"
CHECKLIST = """This build has never spoken to a real phone company. Before it could, the owner has to:

  1. Open a Twilio account and buy a number. Both need a sign-in and a card.
  2. Give this server a public https address. It listens on 127.0.0.1 only, on purpose.
  3. Put TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_NUMBER and PUBLIC_HOST in an untracked .env.
  4. Point the number's voice webhook at https://PUBLIC_HOST/voice.
  5. Keep the signature check on, so that nobody else can start a call.
  6. Get legal advice on recording consent, automated calls, and health privacy rules, and sign
     the needed contracts with every service that would hear a patient.
  7. Have a clinician approve the emergency list. The one here is a demo list.
  8. Test with your own phones only, then again with someone who speaks fast and coughs."""


def missing() -> list[str]:
    return [name for name in NEEDS if not os.environ.get(name)]


# [S20] Twilio signs the full URL and the sorted form fields. No match, no call.
def signature(token: str, url: str, form: dict[str, str]) -> str:
    signed = url + "".join(key + form[key] for key in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), signed.encode(), hashlib.sha1).digest()).decode()


def is_from_twilio(token: str, url: str, form: dict[str, str], given: str) -> bool:
    return hmac.compare_digest(signature(token, url, form), given or "")


def answer_call(host: str, form: dict[str, str]) -> str:
    """The TwiML for a new call: open a stream to this server."""
    return stream_twiml(f"wss://{host}/media", role="caller", call=form.get("CallSid", ""), **{"from": form.get("From", "")})


class TwilioCalls:
    """create_call and update_call, as the fake carrier has them. Status callbacks are left to the owner."""

    def __init__(self):
        if gone := missing():
            raise RuntimeError("not set: " + ", ".join(gone))
        self.account, self.token, self.number = (os.environ[n] for n in NEEDS[:3])

    def _post(self, path: str, form: dict[str, str]) -> dict:
        request = urllib.request.Request(f"{API}/{self.account}/{path}", urllib.parse.urlencode(form).encode())
        request.add_header("Authorization", "Basic " + base64.b64encode(f"{self.account}:{self.token}".encode()).decode())
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.loads(answer.read())

    async def create_call(self, to: str, twiml: str, status=None) -> str:
        return self._post("Calls.json", {"To": to, "From": self.number, "Twiml": twiml})["sid"]

    async def update_call(self, sid: str, twiml: str) -> None:
        self._post(f"Calls/{sid}.json", {"Twiml": twiml})


def run(go_live: bool) -> int:
    print(CHECKLIST)
    if gone := missing():
        print("\nStopped. Not set: " + ", ".join(gone))
        return 1
    print("\nThe values are set." + ("" if go_live else " Stopped, because --go-live was not given."))
    if go_live:
        print("Stopped. Serving a public address is left out of this build. See README, 'Going live'.")
    return 1
