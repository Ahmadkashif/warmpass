"""The wire, the fake carrier and the phone line, over a real local WebSocket."""
import asyncio

import numpy as np
import pytest

from p01_phoneline.g711 import g711_ulaw_encode
from p18_phoneagent import wire
from p18_phoneagent.carrier import Carrier
from p18_phoneagent.phoneline import PhoneLine
from p18_phoneagent.server import Desk, LocalServer, build_app


def tone(seconds: float, rate: int = 16_000, hz: float = 440.0) -> bytes:
    return (np.sin(2 * np.pi * hz * np.arange(int(seconds * rate)) / rate) * 8000).astype("<i2").tobytes()


def twiml(url: str) -> str:
    return f'<Response><Connect><Stream url="{url}"><Parameter name="role" value="caller"/></Stream></Connect></Response>'


def test_messages_have_the_documented_shape():
    out = wire.CarrierMessages("MZ1", "CA1", {"from": "555-0142"})
    start = wire.read(out.start(), wire.FROM_CARRIER)
    assert start["sequenceNumber"] == "1" and start["start"]["mediaFormat"]["encoding"] == "audio/x-mulaw"
    first = wire.read(out.media(b"\xff" * 160), wire.FROM_CARRIER)
    assert first["sequenceNumber"] == "2" and first["media"]["chunk"] == "1" and len(first["media"]["payload"]) == 216
    with pytest.raises(wire.WireError):
        wire.read(wire.clear("MZ1"), wire.FROM_CARRIER)
    with pytest.raises(wire.WireError):
        wire.read(wire.media("MZ1", b"RIFF" + b"\0" * 156), wire.FROM_AGENT)
    with pytest.raises(wire.WireError):
        wire.read(out.start().replace("x-mulaw", "x-l16"), wire.FROM_CARRIER)


def test_sound_survives_the_round_trip_in_pieces():
    pcm, up, down = tone(1.0), wire.Resampler(True), wire.Resampler(False)
    phone = b"".join(wire.to_phone(pcm[i:i + 640], down) for i in range(0, len(pcm), 640))
    back = np.frombuffer(b"".join(wire.to_agent(phone[i:i + 160], up) for i in range(0, len(phone), 160)), dtype="<i2")
    assert len(phone) == 8000 and len(back) == 16_000
    assert abs(np.abs(back[4000:]).max() - 8000) < 400
    assert wire.to_phone(bytes(640), wire.Resampler(False)) == g711_ulaw_encode(np.zeros(160, dtype=np.int16)).tobytes()


async def on_a_call(work, **options):
    """One leg on a real socket. `work(line, leg)` plays the agent."""
    done = asyncio.Event()
    result = {}

    async def agent(line: PhoneLine, start: dict) -> None:
        listener = asyncio.create_task(_collect(line, result))
        result["value"] = await work(line, leg)
        done.set()
        await listener

    async with LocalServer(build_app(agent, Desk(), options)) as server, Carrier() as carrier:
        leg = carrier.new_leg("555-0142")
        await leg.follow(twiml(server.media_url))
        await asyncio.wait_for(done.wait(), 20)
        await leg._close_stream()
        await asyncio.sleep(0.05)
    result["leg"] = leg
    return result


async def _collect(line, result):
    result["frames"] = [frame async for frame in line.frames()]


def test_marks_say_what_was_heard():
    async def work(line, leg):
        await line.play(tone(0.6))
        await line.drain()
        return line.played_frames, len(leg.heard_at)
    played, heard = asyncio.run(on_a_call(work))["value"]
    assert played == 30 and 29 <= heard <= 31


# [S12] The trap this build is most proud of catching.
@pytest.mark.parametrize("trust,honest", [(False, True), (True, False)])
def test_cleared_marks_do_not_count_as_heard(trust, honest):
    async def work(line, leg):
        talking = asyncio.create_task(line.play(tone(2.0)))
        await asyncio.sleep(0.5)
        talking.cancel()
        line.flush()
        await asyncio.sleep(0.3)
        return line.played_frames, len(leg.heard_at)
    played, heard = asyncio.run(on_a_call(work, trust_cleared=trust))["value"]
    assert (played <= heard) is honest, (played, heard)


def test_hold_then_resume_loses_nothing():
    async def work(line, leg):
        talking = asyncio.create_task(line.play(tone(1.0)))
        await asyncio.sleep(0.4)
        line.hold()
        await asyncio.sleep(0.1)
        quiet_from = len(leg.heard_at)
        await asyncio.sleep(0.3)
        quiet_to = len(leg.heard_at)
        line.resume()
        await talking
        await line.drain()
        return quiet_to - quiet_from, line.played_frames, len(leg.heard_at)
    quiet, played, heard = asyncio.run(on_a_call(work))["value"]
    assert quiet == 0 and played == 50 and 50 <= heard <= 58       # up to 100 ms is said twice, never skipped


def test_keys_and_the_callers_voice_arrive():
    async def work(line, leg):
        keys = []
        line.on_digit = keys.append
        leg.say(tone(0.4))
        await leg.press("1961")
        await asyncio.sleep(0.1)
        return keys
    result = asyncio.run(on_a_call(work))
    loud = sum(np.abs(np.frombuffer(f, dtype="<i2")).max() > 4000 for f in result["frames"])
    assert result["value"] == list("1961") and 19 <= loud <= 22


def test_two_legs_hear_each_other_in_a_conference():
    async def go():
        async with Carrier() as carrier:
            a, b = carrier.new_leg("555-0101"), carrier.new_leg("555-0102")
            a.say(tone(1.0))
            for leg in (a, b):
                await carrier.update_call(leg.sid, "<Response><Dial><Conference>c1</Conference></Dial></Response>")
            await asyncio.sleep(0.5)
            return len(b.heard_at), len(a.heard_at), "c1" in carrier.joined_at
    b_heard, a_heard, joined = asyncio.run(go())
    assert b_heard > 15 and a_heard == 0 and joined


def test_nothing_listens_beyond_this_machine():
    with pytest.raises(ValueError):
        LocalServer(build_app(None, Desk()), host="0.0.0.0")
    async def go():
        async with Carrier() as carrier:
            with pytest.raises(ValueError):
                await carrier.new_leg("555-0101").follow(twiml("wss://example.com/media"))
    asyncio.run(go())


def test_a_late_first_frame_does_not_shift_the_clock(monkeypatch):
    from p18_phoneagent import phoneline
    now = [101.0]                                           # the stream began at 100.0, but we were busy for a second
    monkeypatch.setattr(phoneline.time, "monotonic", lambda: now[0])
    line = phoneline.PhoneLine(lambda text: None, "MZ1")
    for i in range(80):
        now[0] = max(101.0, 100.0 + (i + 1) * 0.02)
        line._frame(b"\0" * 640)
    assert abs(line.clock(0.0) - 100.0) < 1e-6
