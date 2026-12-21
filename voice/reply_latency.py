"""How much faster could EVI start speaking if replies were streamed? (roadmap 12; measures only)

    python -m voice.reply_latency [--runs 3]

For a few typical questions, with EVI's real prompt and tools on the local model:
  first sentence   seconds until the model has written its first full sentence (streaming)
  whole reply      seconds until the whole reply is written (what EVI waits for today)
  voice 1st / all  Piper's time to voice the first sentence / the whole reply
Today EVI starts speaking after "whole reply + voice all"; streamed, after "first sentence +
voice 1st". The difference is what streaming could save. Nothing is spoken aloud.
"""
import argparse
import json
import re
import statistics
import time

import httpx

from core.brain import build_tools, system_prompt
from core.config import load_config
from core.language import available_languages, load_language

QUESTIONS = [
    "what is the capital of France",
    "tell me a short joke",
    "explain in a few sentences how a rainbow forms",
    "give me three tips to sleep better",
    "open notepad",
]
SENTENCE_END = re.compile(r"[.!?](\s|$)")
# One client for every call: creating one costs about 1.8 s on the owner's laptop.
CLIENT = httpx.Client(timeout=120)


def stream_reply(cfg: dict, messages: list[dict], tools: list[dict]) -> tuple[float | None, float, str]:
    """(seconds to the first full sentence or None, seconds to the end, the reply text)."""
    payload = {"model": cfg["model"], "messages": messages, "tools": tools, "stream": True,
               "think": False, "keep_alive": cfg.get("keep_alive", "30m"),
               "options": {"temperature": cfg.get("temperature", 0.2),
                           "num_ctx": cfg.get("num_ctx", 4096)}}
    url = cfg.get("base_url", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
    t0 = time.perf_counter()
    first, text = None, ""
    with CLIENT.stream("POST", url, json=payload) as r:
        for line in r.iter_lines():
            if not line:
                continue
            part = json.loads(line)
            text += part.get("message", {}).get("content", "")
            if first is None and SENTENCE_END.search(text):
                first = time.perf_counter() - t0
            if part.get("done"):
                break
    return first, time.perf_counter() - t0, text.strip()


def first_sentence(text: str) -> str:
    m = SENTENCE_END.search(text)
    return text[:m.end()].strip() if m else text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    config = load_config()
    llm = config.get("llm", {})
    tools_cfg = config.get("tools", {})
    lang = load_language(config.get("voice", {}).get("language", "en"))
    packs = [load_language(c) for c in available_languages()]
    apps = list(tools_cfg.get("open_app", {}).get("allowed", {}))
    folders = dict(config.get("voice", {}).get("folders", {}))
    prompt = system_prompt(lang, packs)
    tools = build_tools(apps, folders)
    from voice.assistant import load_speaker
    speaker = load_speaker(config.get("voice", {}))

    stream_reply(llm, [{"role": "user", "content": "hello"}], tools)   # load the model first
    saved = []
    print(f"model {llm.get('model')}, {args.runs} runs each (median seconds)\n")
    print(f"{'question':48} {'1st sent.':>9} {'whole':>6} {'voice 1st':>9} {'voice all':>9}"
          f" {'today':>6} {'stream':>6}")
    for q in QUESTIONS:
        firsts, wholes, v1s, vas, text = [], [], [], [], ""
        for _ in range(args.runs):
            first, whole, text = stream_reply(
                llm, [{"role": "system", "content": prompt}, {"role": "user", "content": q}], tools)
            firsts.append(first if first is not None else whole)
            wholes.append(whole)
            if text:
                v1s.append(speaker.synthesize(first_sentence(text))[2])
                vas.append(speaker.synthesize(text)[2])
        f, w = statistics.median(firsts), statistics.median(wholes)
        v1 = statistics.median(v1s) if v1s else 0.0
        va = statistics.median(vas) if vas else 0.0
        today, streamed = w + va, f + v1
        saved.append(today - streamed)
        print(f"{q[:48]:48} {f:9.2f} {w:6.2f} {v1:9.2f} {va:9.2f} {today:6.2f} {streamed:6.2f}"
              f"   ({len(text.split())} words)")
    print(f"\nstreaming would start speaking {statistics.median(saved):.2f} s sooner (median), "
          f"{max(saved):.2f} s at most.")
    print("For scale: about 2.2 s end-of-speech wait and 2.1 s speech-to-text come before this.")


if __name__ == "__main__":
    main()
