"""The facts the user has taught AMOG."""

import requests

from amog import llm, storage


class MemoryMixin:
    def teach(self, fact):
        fact = fact.strip().rstrip(".")
        if not fact:
            print("bot> Tell me what to remember, e.g.  remember my favorite color is blue")
            return
        if fact.lower() in (f.lower() for f in self.facts):
            print("bot> I already know that.")
            return
        self.facts.append(fact)
        storage.save_json(storage.paths.memory_file, self.facts)
        print(f"bot> Got it, I'll remember that. ({len(self.facts)} things learned)")

    def show_memory(self):
        if not self.facts:
            print("bot> I haven't learned anything yet. Try:  remember <something>")
            return
        for i, fact in enumerate(self.facts, 1):
            print(f"  {i}. {fact}")

    def forget(self, arg):
        try:
            index = int(arg) - 1
            removed = self.facts.pop(index)
        except (ValueError, IndexError):
            print("bot> Use /forget <number> with a number from /memory.")
            return
        storage.save_json(storage.paths.memory_file, self.facts)
        print(f"bot> Forgot: {removed}")

    def autolearn(self, text):
        """Quietly save lasting facts the user mentioned about themselves in a normal message."""
        prompt = (
            "List lasting facts or preferences the user states about themselves or their life in the "
            "message below (name, job, location, family, pets, likes, projects). One short fact per line, "
            "written like 'The user's dog is named Max'. Ignore questions, requests and temporary things. "
            "If there are none, reply with exactly NONE.\n\nMessage: " + text
        )
        try:
            reply = llm.complete([{"role": "user", "content": prompt}], temperature=0, timeout=120)
        except (requests.RequestException, KeyError, ValueError):
            return  # learning is a bonus; never interrupt the chat if it fails
        for line in reply.splitlines():
            fact = line.strip(" -*\t")
            known = [f.lower() for f in self.facts]
            if fact and fact.upper() != "NONE" and len(fact) < 200 and fact.lower() not in known:
                self.facts.append(fact)
                storage.save_json(storage.paths.memory_file, self.facts)
                print(f"  (learned: {fact})")
