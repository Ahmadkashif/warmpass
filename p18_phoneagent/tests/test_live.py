"""The untested real path stays off, and its signature check follows Twilio's published recipe."""
import base64
import hashlib
import hmac
from xml.etree import ElementTree

import pytest

from p18_phoneagent import twilio_live as live


def test_it_stops_without_keys(monkeypatch, capsys):
    for name in live.NEEDS:
        monkeypatch.delenv(name, raising=False)
    assert live.run(go_live=True) == 1 and "never spoken to a real phone company" in capsys.readouterr().out
    with pytest.raises(RuntimeError):
        live.TwilioCalls()


def test_a_forged_request_is_refused():
    form, url = {"From": "555-0123", "CallSid": "CA1"}, "https://example.test/voice"
    good = base64.b64encode(hmac.new(b"token", (url + "CallSidCA1From555-0123").encode(), hashlib.sha1).digest()).decode()
    assert live.is_from_twilio("token", url, form, good)
    assert not live.is_from_twilio("token", url, form | {"From": "555-0199"}, good) and not live.is_from_twilio("token", url, form, "")


def test_the_real_twiml_opens_a_secure_stream():
    root = ElementTree.fromstring(live.answer_call("example.test", {"CallSid": "CA1", "From": "555-0123"}))
    assert root.find("Connect/Stream").get("url") == "wss://example.test/media"
