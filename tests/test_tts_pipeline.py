"""Voice pipelining (owner's choice 2026-12-21): sentence 2 is voiced while sentence 1 plays.
A fake voice and a fake sound stream stand in for Piper and the speakers."""
import threading
import time

import numpy as np
import pytest

from ui.status import Status
from voice.tts import sentence_spans, speak_in_sentences, split_sentences

RATE = 1000                       # 1000 samples a second: 0.1 s blocks are 100 samples


@pytest.mark.parametrize("text, sentences", [
    ("Sure. It is 5 km away! Why?", ["Sure.", "It is 5 km away!", "Why?"]),
    ("One sentence only", ["One sentence only"]),
    ("Pi is 3.14 exactly.", ["Pi is 3.14 exactly."]),          # no split inside a number
    ("Wait\u2026 then go.", ["Wait\u2026", "then go."]),
    ("", []),
    ("   ", []),
])
def test_split_sentences(text, sentences):
    assert split_sentences(text) == sentences


def test_spans_cover_the_reply_in_order():
    spans = sentence_spans(["Hi.", "How are you today?"])
    assert spans[0][0] == 0 and spans[-1][1] == pytest.approx(1.0)
    assert spans[0][1] == spans[1][0] and spans[0][1] < 0.3     # the short one is a small part


class FakeStream:
    def __init__(self, log, play_seconds=0.0):
        self.log, self.play_seconds = log, play_seconds

    def write(self, block):
        assert block.ndim == 2 and block.shape[1] == 1 and block.dtype == np.int16
        self.log.append(("write", block.shape[0]))
        time.sleep(self.play_seconds)

    def stop(self):
        self.log.append(("stop",))

    def abort(self):
        self.log.append(("abort",))

    def close(self):
        self.log.append(("close",))


def fake_voice(log, seconds_each=0.0, samples=250):
    def synthesize(text):
        log.append(("voice", text))
        time.sleep(seconds_each)
        return np.ones(samples, dtype=np.int16), RATE, seconds_each
    return synthesize


def test_every_sentence_is_played_in_order_on_one_stream():
    log, started = [], []
    opened = []

    def open_stream(rate):
        opened.append(rate)
        return FakeStream(log)

    first = speak_in_sentences(["One.", "Two.", "Three."], fake_voice(log), open_stream,
                               threading.Event(), lambda i, a, r: started.append(i))
    assert opened == [RATE] and started == [0, 1, 2] and first == 0.0
    writes = [x[1] for x in log if x[0] == "write"]
    assert writes[0] == int(RATE * 0.15)                       # the lead silence, once
    assert sum(writes[1:]) == 3 * 250                          # all audio, in 0.1 s pieces
    assert max(writes[1:]) == 100
    assert log[-2:] == [("stop",), ("close",)]                 # the end is played, not cut


def test_the_next_sentence_is_voiced_while_one_plays():
    log = []
    speak_in_sentences(["One.", "Two."], fake_voice(log, seconds_each=0.05),
                       lambda rate: FakeStream(log, play_seconds=0.03), threading.Event())
    writes = [i for i, x in enumerate(log) if x[0] == "write"]
    last_write_of_one = writes[3]                  # lead silence + 3 pieces of sentence one
    assert log.index(("voice", "Two.")) < last_write_of_one     # two was voiced while one played


def test_a_stop_cuts_it_off_and_skips_the_rest():
    log, cancel = [], threading.Event()

    def started(i, audio, rate):
        if i == 0:
            cancel.set()                                       # the stop button, mid-reply

    speak_in_sentences(["One.", "Two.", "Three."], fake_voice(log, samples=1000),
                       lambda rate: FakeStream(log), cancel, started)
    assert ("abort",) in log and ("stop",) not in log
    assert [x for x in log if x[0] == "write"] == [("write", 150)]   # only the lead silence


def test_nothing_to_say_opens_no_stream():
    opened = []
    assert speak_in_sentences([], fake_voice([]), lambda r: opened.append(r), threading.Event()) is None
    assert opened == []


def test_a_voice_error_still_closes_the_stream():
    log = []

    def broken(text):
        if text == "Two.":
            raise RuntimeError("voice failed")
        return np.ones(100, dtype=np.int16), RATE, 0.0

    speak_in_sentences(["One.", "Two."], broken, lambda r: FakeStream(log), threading.Event())
    assert log[-1] == ("close",)                               # it ends instead of hanging


def test_captions_follow_the_sentences():
    now = [0.0]
    status = Status(clock=lambda: now[0])
    status.speaking([0.5] * 10, 0.0, (0.0, 0.25))             # sentence 1: 0.8 s
    status.speaking_more([0.5] * 30, (0.25, 1.0))             # sentence 2: 2.4 s
    now[0] = 0.4
    assert status.snapshot().progress == pytest.approx(0.125)  # half of the first sentence
    now[0] = 0.8 + 1.2
    assert status.snapshot().progress == pytest.approx(0.625)  # half of the second
    now[0] = 10.0
    assert status.snapshot().progress == 1.0
