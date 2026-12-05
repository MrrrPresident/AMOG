"""The tools the model may call during normal chat (Ollama function calling)."""

from amog import commands

# Tools the model may call during normal chat (Ollama function calling).
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": query_help}},
                "required": ["query"],
            },
        },
    }
    for name, description, query_help in (
        (
            "web_search",
            "Search the internet for current or factual information and read the top pages.",
            "What to search for",
        ),
        ("show_image", "Find a picture on the web and show it to the user.", "What to search for"),
        (
            "search_knowledge",
            "Search the user's knowledge folder: their files and your saved notes, including stock market and chart "
            "basics.",
            "Keywords to look for",
        ),
        ("get_news", "Get today's headlines from one of the news feeds.", "The feed name, for example tech"),
        (
            "get_stock",
            "Get a year of real prices and indicators for a stock, index or currency, and show the user a chart.",
            "The ticker symbol, for example AAPL, SHOP.TO, ^GSPC or BTC-USD",
        ),
        (
            "technical_analysis",
            "Work out a stock's indicators and signals (RSI, MACD, Bollinger Bands, support, resistance, moving "
            "averages) and measure how each signal has actually done on that stock.",
            "The ticker symbol, for example AAPL",
        ),
    )
]
TOOLS.append(
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Show the user one of your own screens when they ask for it in any language: their "
            "practice portfolio, graphs, memory, lessons and so on. The result is already shown to them, so just add "
            "a sentence.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"enum": list(commands.MODEL_COMMANDS)},
                    "argument": {"type": "string", "description": "Only for chart: the ticker symbols"},
                },
                "required": ["command"],
            },
        },
    }
)
TOOLS.append(
    {
        "type": "function",
        "function": {
            "name": "save_note",
            "description": "Save research findings to your notes so you can find them later with search_knowledge.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "A short topic name"},
                    "content": {"type": "string", "description": "The findings, with the links of their sources"},
                },
                "required": ["title", "content"],
            },
        },
    }
)
