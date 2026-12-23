"""The messages on the media WebSocket, in Twilio's shape, and the audio inside them.

What it is: builders and a strict reader for connected, start, media, mark,
dtmf, stop and clear, plus the change between 8 kHz mu-law and 16 kHz PCM.
Why it exists in a voice agent: this is where a phone call becomes data. 50
JSON messages a second each way, 160 bytes of sound in each, no WAV header.
Shapes follow twilio.com/docs/voice/media-streams/websocket-messages.
"""
from __future__ import annotations

import base64
import json

import numpy as np
from scipy.signal import firwin, lfilter

from p01_phoneline.g711 import g711_ulaw_decode, g711_ulaw_encode
from p18_phoneagent import AGENT_RATE_HZ, FRAME_MS, PHONE_FRAME_BYTES, PHONE_RATE_HZ

FILTER_TAPS = 63                        # 2 ms of delay at 16 kHz
PASS_HZ = 3_700
MEDIA_FORMAT = {"encoding": "audio/x-mulaw", "sampleRate": PHONE_RATE_HZ, "channels": 1}
FROM_CARRIER = ("connected", "start", "media", "mark", "dtmf", "stop")
FROM_AGENT = ("media", "mark", "clear")


class WireError(ValueError):
    """A message that the other side would not understand."""


# ---- carrier to agent --------------------------------------------------------------------------

class CarrierMessages:
    """Numbers every message in order, as the carrier does. Numbers travel as strings."""

    def __init__(self, stream_sid: str, call_sid: str, parameters: dict[str, str] | None = None):
        self.stream_sid, self.call_sid, self.parameters = stream_sid, call_sid, parameters or {}
        self.sequence = self.chunk = 0

    def _numbered(self, event: str, body: dict) -> str:
        self.sequence += 1
        return json.dumps({"event": event, "sequenceNumber": str(self.sequence), event: body, "streamSid": self.stream_sid})

    @staticmethod
    def connected() -> str:
        return json.dumps({"event": "connected", "protocol": "Call", "version": "1.0.0"})

    # [S4] `start` comes once and says which call this is and how the sound is packed.
    def start(self) -> str:
        return self._numbered("start", {"streamSid": self.stream_sid, "callSid": self.call_sid, "tracks": ["inbound"],
                                        "mediaFormat": MEDIA_FORMAT, "customParameters": self.parameters})

    def media(self, mulaw: bytes) -> str:
        self.chunk += 1
        return self._numbered("media", {"track": "inbound", "chunk": str(self.chunk), "timestamp": str((self.chunk - 1) * FRAME_MS),
                                        "payload": base64.b64encode(mulaw).decode()})

    def mark(self, name: str) -> str:
        return self._numbered("mark", {"name": name})

    def dtmf(self, digit: str) -> str:
        return self._numbered("dtmf", {"track": "inbound_track", "digit": digit})

    def stop(self) -> str:
        return self._numbered("stop", {"callSid": self.call_sid})


# ---- agent to carrier --------------------------------------------------------------------------

def media(stream_sid: str, mulaw: bytes) -> str:
    return json.dumps({"event": "media", "streamSid": stream_sid, "media": {"payload": base64.b64encode(mulaw).decode()}})


def mark(stream_sid: str, name: str) -> str:
    return json.dumps({"event": "mark", "streamSid": stream_sid, "mark": {"name": name}})


def clear(stream_sid: str) -> str:
    return json.dumps({"event": "clear", "streamSid": stream_sid})


def read(text: str, allowed: tuple[str, ...]) -> dict:
    """One message, checked. `payload` comes back as bytes."""
    try:
        message = json.loads(text)
        event = message["event"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise WireError(f"not a stream message: {text[:60]!r}") from error
    if event not in allowed:
        raise WireError(f"unexpected event {event!r}")
    if event == "start" and message["start"]["mediaFormat"] != MEDIA_FORMAT:
        raise WireError(f"unexpected sound format {message['start']['mediaFormat']}")
    if event == "media":
        message["payload"] = base64.b64decode(message["media"]["payload"], validate=True)
        if message["payload"][:4] == b"RIFF":
            raise WireError("the payload has a WAV header")
    return message


# ---- the sound ---------------------------------------------------------------------------------

class Resampler:
    """Doubles or halves the rate, frame by frame, and remembers the edge between frames."""

    def __init__(self, up: bool):
        self.up = up
        self.taps = firwin(FILTER_TAPS, PASS_HZ, fs=AGENT_RATE_HZ) * (2 if up else 1)
        self.state = np.zeros(FILTER_TAPS - 1)

    def push(self, audio: np.ndarray) -> np.ndarray:
        if self.up:
            audio = np.stack([audio, np.zeros_like(audio)], axis=1).ravel()
        out, self.state = lfilter(self.taps, 1.0, audio, zi=self.state)
        return out if self.up else out[::2]


# [S5] 160 bytes in, 640 bytes out. The missing half of the spectrum does not come back.
def to_agent(mulaw: bytes, up: Resampler) -> bytes:
    return _pcm(up.push(g711_ulaw_decode(np.frombuffer(mulaw, dtype=np.uint8)).astype(np.float64)))


def to_phone(pcm16k: bytes, down: Resampler) -> bytes:
    audio = down.push(np.frombuffer(pcm16k, dtype="<i2").astype(np.float64))
    return g711_ulaw_encode(np.clip(np.round(audio), -32768, 32767).astype(np.int16)).tobytes()


def _pcm(audio: np.ndarray) -> bytes:
    return np.clip(np.round(audio), -32768, 32767).astype("<i2").tobytes()


def frames(mulaw: bytes) -> list[bytes]:
    """20 ms pieces, the last one filled up with mu-law silence."""
    return [mulaw[i:i + PHONE_FRAME_BYTES].ljust(PHONE_FRAME_BYTES, b"\xff") for i in range(0, len(mulaw), PHONE_FRAME_BYTES)]
