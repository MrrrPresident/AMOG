"""Who the assistant is talking to, and so what it may do. A guest gets only what is listed here: anything new is off
by default."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    personal: bool  # True: it uses and changes the owner's memory, files, notes and logs. False: it never touches them.
    tools: frozenset | None  # what the model may call; None means every tool
    commands: frozenset | None  # what may be typed; None means every command

    def allows_tool(self, name):
        return self.tools is None or name in self.tools

    def allows_command(self, name):
        return self.commands is None or name in self.commands


OWNER = Profile(personal=True, tools=None, commands=None)
GUEST = Profile(
    personal=False,
    tools=frozenset({"web_search", "show_image", "get_news", "get_stock", "technical_analysis"}),
    commands=frozenset({"help", "news", "search", "read", "stock", "ta", "chart", "impact", "reset"}),
)
