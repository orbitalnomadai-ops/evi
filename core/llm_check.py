"""Text chat with EVI's brain, through the hub's permission gate.

  python -m core.llm_check

Needs: Ollama running with the model from config [llm], and the hub running
(python -m core.run) if you want actions to actually happen.
"""
import httpx

from core.brain import Brain
from core.config import load_config
from core.hub_client import send_to_hub
from core.hybrid import make_client
from core.llm import LLMError
from voice.commands import describe_spoken


def main() -> None:
    cfg = load_config()
    llm, voice = cfg["llm"], cfg["voice"]
    apps = list(cfg["tools"]["open_app"]["allowed"].keys())
    folders = voice.get("folders", {})
    client = make_client(llm)
    brain = Brain(client, apps, folders, voice.get("max_commands", 3),
                  llm.get("max_history_messages", 12))
    hub_url = cfg["hub"]["url"]

    online = f", online '{client.online.model}' (mode {client.mode})" if client.online else ""
    print(f"EVI brain test, local model '{llm['model']}'{online}. Type a message. "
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

            change = brain.connection_change()
            if change:
                print(f"  ({'went ' + change if change != 'cap' else 'monthly limit reached'})")
            parts = [reply.text] if reply.text else []
            for request in reply.requests:
                try:
                    parts.append(describe_spoken(send_to_hub(hub, hub_url, request), folders))
                except httpx.HTTPError:
                    parts.append("The hub is not running.")
                    break
            answer = " ".join(parts) or "I have nothing to add."
            print(f"EVI: {answer}")
            print(f"  ({client.state}: {client.model_name}, {reply.seconds:.1f} s; "
                  f"proposed {[r['action'] for r in reply.requests]})")
            if client.state == "offline" and client.last_problem:
                print(f"  (online failed: {client.last_problem})")
            if reply.rejected:
                print(f"  (ignored for safety: {reply.rejected})")
            if reply.note:
                print(f"  {reply.note}")
            print()
            brain.remember(text, answer)


if __name__ == "__main__":
    main()