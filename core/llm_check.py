"""Text chat with EVI's brain, through the hub's permission gate.

  python -m core.llm_check

Needs: Ollama running with the model from config [llm], and the hub running
(python -m core.run) if you want actions to actually happen.
"""
import httpx

from core.brain import Brain
from core.config import load_config
from core.hub_client import send_to_hub
from core.llm import DEFAULT_URL, LLMError, OllamaClient
from voice.commands import describe_spoken


def main() -> None:
    cfg = load_config()
    llm, voice = cfg["llm"], cfg["voice"]
    apps = list(cfg["tools"]["open_app"]["allowed"].keys())
    folders = voice.get("folders", {})
    client = OllamaClient(llm["model"], llm.get("base_url", DEFAULT_URL),
                          num_ctx=llm.get("num_ctx", 4096),
                          temperature=llm.get("temperature", 0.2))
    brain = Brain(client, apps, folders, voice.get("max_commands", 3),
                  llm.get("max_history_messages", 12))
    hub_url = cfg["hub"]["url"]

    print(f"EVI brain test, model '{llm['model']}'. Type a message. "
          "'forget' clears memory, 'q' quits.\n")
    with httpx.Client(timeout=10) as hub:
        while True:
            text = input("You: ").strip()
            if not text:
                continue
            if text.lower() in {"q", "quit", "exit"}:
                break
            if text.lower() == "forget":
                brain.forget()
                print("  (memory cleared)\n")
                continue
            try:
                reply = brain.respond(text)
            except LLMError as e:
                print(f"  {e}\n")
                continue

            parts = [reply.text] if reply.text else []
            for request in reply.requests:
                try:
                    parts.append(describe_spoken(send_to_hub(hub, hub_url, request), folders))
                except httpx.HTTPError:
                    parts.append("The hub is not running.")
                    break
            answer = " ".join(parts) or "I have nothing to add."
            print(f"EVI: {answer}")
            print(f"  ({reply.seconds:.1f} s; proposed {[r['action'] for r in reply.requests]})")
            if reply.rejected:
                print(f"  (ignored for safety: {reply.rejected})")
            if reply.note:
                print(f"  {reply.note}")
            print()
            brain.remember(text, answer)


if __name__ == "__main__":
    main()