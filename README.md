# Local chatbot

A chatbot that runs entirely on your computer. It can:

- **Chat** using a small local AI model (through Ollama, free, no account needed)
- **Learn** facts you teach it and remember them next time (saved in `memory.json`)
- **Read the news** from RSS feeds and summarize headlines or full articles
- **Use your own files**: anything in the `knowledge` folder is searched when it's relevant
- **Do research** on the web and save its findings as notes it can find later
- **Read the markets**: real prices, indicators and charts, plus pictures of graphs you give it

## Setup (one time)

1. Install Ollama from https://ollama.com
2. Download a model (about 8 GB, sized for a 12 GB graphics card like the RX 7700 XT; pick another size from the table in Notes if yours differs):
   ```
   ollama pull gemma4:12b
   ```
3. Install the Python packages:
   ```
   pip install -r requirements.txt
   ```

## Run

```
python bot.py
```

Make sure Ollama is running (it starts automatically after install on most systems).

**Prefer a window to the terminal?** Run:

```
python gui.py
```

It opens a chat window with a text box and a Send button, and reads replies aloud in English, French or Turkish (voices download once into `voices/`). The buttons under the title control the speech: ⏪ Back and ⏩ Skip move one sentence, ⏸ Pause/▶ Resume, ■ Stop, and ↻ Replay reads the last reply again. All the commands below work there too. Tkinter comes with Python on Windows; the voice uses `piper-tts` from `requirements.txt`.

## Using AMOG from anywhere

`python web.py` runs AMOG as a web page, with the same chat, voice, + button, graphs and charts, on a phone or any computer. AMOG still runs on this PC, so **the PC must be on, awake and signed in**.

1. Choose a password, once: `python web.py --set-password`. Only a salted hash is stored.
2. Start it when you sign in, in the background: `python web.py --install` (`--uninstall` stops that). It's now at http://127.0.0.1:8765 on this PC.
3. Install [Tailscale](https://tailscale.com/download) on this PC and your phone, and sign in with the same account on both.
4. On this PC, run `tailscale serve --bg 8765`. It prints a private `https://...ts.net` address that only your own devices can reach. Open that on your phone and add it to your home screen.

To get AMOG's icon on an Android home screen, remove any old shortcut, then in Chrome open the page and choose **Add to Home screen** or **Install app**. Drag the small handle under the buttons to resize the wave, all the way up to hide it. Double-click it, or clear the site's data, to get the original size back. The desktop window (`gui.py`) has the same handle.

Don't use `tailscale funnel`, port forwarding or any other public tunnel: those put AMOG on the open internet. AMOG can read your files, change its memory and move its data, so a password shouldn't be its only protection.

Other things to know:
- **One conversation:** every device logged in sees the same chat, and only one message runs at a time, guests included. If your signal drops, the answer is waiting when you reconnect. The chat on screen resets when `web.py` restarts, which also logs you out.
- **Use the web page or the desktop window, not both at once:** each keeps its own copy of what it has learned in memory, and the last one to save wins.
- **Uploads** go to this PC and are deleted once read, up to 25 MB each. To keep a file for good, put it in the `knowledge` folder on the PC.
- **`quit`** doesn't stop the web version, because you couldn't restart it from your phone.
- **Five wrong passwords** pause logins for 5 minutes.
- **Linux:** the web page needs no desktop, but the voice code also needs `python3-tk` installed, and `--install` is Windows-only.

## Guest links

To let someone use AMOG for a while, press **Guest link** on the web page, choose how long it lasts (15 minutes to 24 hours), and send them the link. It's shown once.

- **It works once, on one device.** Previewing it in a messaging app doesn't use it up: the guest has to press Start. Opening it while logged in as yourself is refused, so you can't use it up by accident either.
- **They get their own chat,** with web search, stocks, charts, technical analysis and news. They can't see your chats, memory, knowledge folder, notes, practice portfolios or logs, and they can't upload files. These are refused by the server, not just hidden, and anything new is off for guests until it's added to `amog/assistant/profile.py`.
- **Nothing is saved.** Their chat is kept in memory only and is dropped when the time runs out, when they press Leave, when you end it, or when `web.py` restarts. You see only that a link is in use and when it ends, never what they said.
- **They can't reach your network through AMOG.** Pages it opens for a guest must be on the public internet, so it won't read this PC or your other devices for them.
- **They wait their turn.** There's one GPU, so if you're both asking, the second message waits, and a long answer holds up the other person.

**A guest also needs a way to reach this PC,** because AMOG stays private on Tailscale. They install Tailscale with their own free account, and you share only this PC with them from the [Machines page](https://login.tailscale.com/admin/machines) (the machine's menu, then **Share**). Remove them there afterwards: the guest link ends by itself, but their Tailscale access doesn't. Until you remove them they can try anything else on this PC that accepts network connections, which you can limit with Tailscale's access rules. Don't use `tailscale funnel` for a guest: that puts AMOG on the open internet.

## Using it

| You type | What happens |
|---|---|
| `remember my dog is named Max` | Saves the fact permanently |
| `/memory` | Lists everything it has learned |
| `/forget 2` | Deletes fact number 2 |
| `/news` or `/news tech` | Fetches headlines and summarizes them |
| `what's the science news?` | Same as `/news science` |
| `/search <question>` or `look up <question>` | Searches the web and answers from the top results |
| `/read 3` | Opens headline or search result 3 and summarizes it |
| `/doc <file path>` or the ▤ Document button | Opens a PDF, Word `.docx` or text file, summarizes it, then answers your questions about it. Automatic web search is off while it's open, so the file's text stays on your computer. Only the first 30,000 characters are read (you're told if it's cut). Scanned PDFs have no text to read |
| `/closedoc` | Closes the document (`/reset` does too) |
| `/doc chart.png` | Reads a picture, such as a screenshot of a graph. Values read from a picture are approximate |
| `research <topic>` | Runs several web searches, saves the findings and their links in `knowledge/notes`, then answers |
| `/stock AAPL` or `how is Apple stock doing?` | Shows a one-year chart and explains the price, moving averages, RSI and volume |
| `/ta AAPL` or `what do the signals say on Apple?` | Technical analysis: where the stock stands on its moving averages, RSI, MACD, Bollinger Bands, support and resistance, plus how each of 12 signals has really done on that stock |
| `/chart AAPL` or `/chart AAPL MSFT` | Opens an interactive chart in your browser: ranges from 1D to Max, candles or a line, moving averages, Bollinger Bands, volume, RSI, MACD, hover, drag and zoom. Several tickers are compared in percent |
| `/knowledge` | Shows where the knowledge folder is and how many files it holds |
| `/impact` or `how will tariffs affect stocks?` | Links today's events, or the one you name, to possible effects on stocks, using fresh news, approved finance sources and measured market moves |
| `/storage` | Shows where its data is, how big it has grown and the free space left |
| `/moveto O:\AMOG-data` | Moves all its data to a new place |
| `/addfeed sports <rss-url>` | Adds a new news source |
| `/feeds` | Lists news sources |
| `/reset` | Clears the current conversation |
| `/quit` | Exit |

You don't need the `/`, and the commands also have French and Turkish words: `portfolio`, `portefeuille` and `portföyüm` all work, as do `chart AAPL`, `graphique AAPL` and `grafik AAPL`. A word only counts as a command if what follows fits it, so "stock market crash" is still a sentence. Tickers must be in capitals without a `/`. In other languages, or in your own words, just ask: the model can open the read-only screens (portfolio, graphs, memory, lessons, charts), but anything that changes data must be typed as a command. To add a language, add it to `LANGUAGES` and its words to `COMMAND_WORDS` in `amog/commands.py`. Everything AMOG writes in the chat follows the language you last wrote in: help, reports, `/ta`, and status messages, in any language the model knows. Outside English this adds a short wait, about a second for a status line and longer for a big report. If a translation changes a number or a link, you get that part in English instead. The window's buttons, the graph pages, the market logs and the file names stay in English.

Anything else is just a normal conversation. AMOG decides by itself when to **search the web** (news, weather, prices, recent facts, anything it's unsure of) and when to **show a picture** ("show me a red panda"); you don't need to say "search". Pictures appear in the window (`gui.py`); the terminal prints their link. Every message and reply in the window has a **Copy** link under it. Replies are shown formatted, with bullets, bold, headings, tables and code instead of the symbols the model writes, in the window and on the web page. Copy gives you the tidy text. The terminal still shows the symbols.

## Feeding it your own data

Put files in the `knowledge` folder: PDF, Word `.docx`, text, Markdown, CSV, saved web pages (`.html`) or code, in any subfolders. New and changed files are read automatically the next time it looks something up, and deleted ones are forgotten. Nothing is uploaded. The search index, `knowledge_index.sqlite`, can be deleted at any time and is rebuilt from the folder. Notes it saves go in `knowledge/notes`, as files you can read, edit or delete; it adds to a note and never overwrites one.

It searches by keyword, so a question worded very differently from the file can miss, and Turkish word endings match poorly. Excel, PowerPoint, old `.doc` files and scanned PDFs are skipped.

Don't put secrets in this folder. Web search stays on, and a page or file with hidden instructions could in principle get the model to send what it has read in a search. Use `/doc`, which turns web search off, for a private file.

Web searches about finance (stocks, investing, inflation, trading and so on, in English, French or Turkish) only use an approved list of sites: regulators and central banks such as the SEC, Investor.gov, FINRA, the Federal Reserve, the Bank of Canada and the AMF, then established publishers such as Investopedia, Morningstar, Reuters and Bloomberg. Edit the list at the top of `amog/research.py` (`OFFICIAL_FINANCE_SITES` and `ESTABLISHED_FINANCE_SITES`). Finance questions are always looked up there before it answers, which adds several seconds. If none of them has results, it says so rather than using other sites. This limits where information comes from, but it doesn't check each claim: reputable sources can be wrong or out of date, and the model can misread them, so check the linked source before relying on anything.

Market data comes from Yahoo Finance's unofficial feed, which is free but can be delayed, change or stop working. This is a learning tool: the numbers are real, but the model's explanations can be wrong, chart reading doesn't predict prices, and none of it is financial advice.

## Just say what you want

You don't need exact commands. Say it in a sentence, in any language: "forget fact 2", "oublie le fait numéro 2" or "vergiss Fakt Nummer 2". Anything that changes something (remembering, forgetting, moving data, adding a news source, approving a lesson, clearing the chat, closing) asks you first and spells out exactly what it would do, and it does nothing unless you clearly say yes. File paths, numbers and web addresses must be in your own message. It only reads what you typed, so a web page or a file can't trigger a command. If you're unsure of the wording, the `/` commands always work, and messages over 300 characters are never treated as commands.

## Technical analysis

`/ta` is worked out in code, and the model then explains the report, checked against it. For each signal it measures how often the stock beat the market (SPY) 21 trading days later, compared with how often it does on an ordinary day. Each signal fires at a close and is measured from the next day's open, so hindsight can't creep in. Signals too close together count once.

A verdict of "possible edge" needs at least 20 cases, a gap too big to expect by chance across 12 signals, and to hold in both the earlier and later half of the history. Most signals on most stocks will say "no clear edge", which is a real finding. The self-check runs the same test on random prices to confirm it almost never claims an edge there. Costs and dividends aren't counted, the stocks tested are ones that survived, and a past pattern can stop working. None of it predicts prices or is financial advice.

## Events and stocks

For each event, `/impact` gives how it could reach markets, the sectors likely helped or hurt, a confidence level, what the measured moves show so far and what would prove it wrong. The moves are calculated in code for the S&P 500, 11 sector funds, oil, gold, the dollar, Treasury yields and the VIX, so the numbers are real. The links between them and the news are the model's reasoning: markets move for many reasons at once, and a move at the same time as an event doesn't prove the event caused it. Treat these as ideas to check, not predictions or financial advice.

## How it checks itself

- **Answers are checked before you see them.** Any answer resting on sources (your files, a search, official figures, an open document) is held back and checked. Code compares its numbers and links with the sources, and a second pass of the model looks for specific claims they don't support. Anything failing is corrected, and whatever still can't be confirmed is listed for you. Made-up links are always removed. Plain chat isn't checked, so it stays fast.
- **You see what it used.** A `Sources` line lists each site or file and how it was used: official or established, page read or summary only.
- **Official figures come straight from the publisher** for Federal Reserve decisions, the Bank of Canada's policy rate and US CPI inflation.
- **Files are searched by meaning as well as keywords**, using the small `nomic-embed-text` model on the CPU (`ollama pull nomic-embed-text`). Without it, keyword search still works.
- **`/scorecard` keeps it honest.** Each `/impact` on real current events logs its predictions in `predictions.jsonl` with the starting prices. After 30 days, `/scorecard` compares them with what happened, by confidence level. Sectors are judged against the whole market. Don't read much into fewer than 30 predictions.

The second pass is the same model, so it can miss mistakes or flag correct claims. It reduces errors but doesn't guarantee an answer is right.

## The accuracy test

`python eval_bot.py` asks the real model every question in `eval_questions.json` and scores the replies with fixed rules. Answers that change, like the latest Fed decision, are fetched live, separately from the bot's own code. Each run is saved in `eval_results/` and compared with the last. It uses made-up files in a temporary folder, so your memory and files aren't touched.

Add your own questions to a new `my_questions.json`:

```json
[
  {"id": "mine-1", "category": "my questions", "q": "your question", "all": ["must contain this"], "any": ["or this", "or that"], "none": ["must not contain this"]}
]
```

## Practice trading

AMOG runs four portfolios of fake money ($100,000 each) on real prices, for 12 months: `main` (balanced), `cautious`, `news` and `trend`. It uses no broker and no account, and nothing in it can place a real trade.

- **Reads:** every day at 8:30, 12:00, 16:00 and 18:00 New York time while the PC is on and you're signed in, it reads the markets and the news and adds them to `knowledge/market-log/`, so you can read the logs or just ask it. Missed reads are logged as missed; the most recent one runs late.
- **Decisions:** after each trading day's close (the 18:00 read), each strategy may propose up to 5 trades, with a reason and a source. If the PC was off, it can still decide until the next market open, and after that the decision is counted as missed, because it would already know that price.
- **Fills:** at the next day's opening price, with a 0.1% cost for slippage. Code enforces the limits: no more than 10% in a stock or 25% in a fund when buying, no short selling or borrowing, and at least 30% cash for `cautious`. Values catch up on days the PC was off.
- **Results:** `/portfolio` or `python simulator.py --report` compares each one with the S&P 500 fund (SPY) and with 5,000 random portfolios, shows the "what if" branches (the trades against not trading, or the opposite) and tracks how each confidence level did. Reports are also saved in `knowledge/simulation-reports/` after 1, 3, 6 and 12 months. A portfolio 15 points behind SPY is flagged, but it isn't stopped.
- **Graphs:** the ▦ Graphs button, `dashboard` or `/dashboard` or `python -m amog.dashboard` opens a page showing each portfolio against the market and random portfolios, its holdings, the "what if" results, how its confidence has held up, and every decision with its reasons. It's one local file with no outside scripts, rebuilt after each read, and an open page reloads itself every 5 minutes.
- **Lessons:** every 30 days, each portfolio with at least 10 finished orders drafts up to 3 lessons from its results. Any that quote numbers its results don't contain are dropped. Nothing changes until you decide: `/lessons` lists them, and `/lessons approve 3` or `/lessons reject 3` settles one. Approved lessons go into that portfolio's future decisions (its latest 5) and into `knowledge/lessons/`. A pattern from a few trades can be luck, and approving lessons also changes a strategy partway through, which makes results before and after harder to compare.
- **Crash replays:** `python simulator.py --stress` throws reckless orders at the rules through 2008, 2020 and 2022. It checks only that the rules hold, and doesn't show returns.

Dividends aren't counted, for the portfolios or for SPY, and it buys fractions of shares. The reads and decisions use your GPU for a minute or so each time, even if you're doing something else. `python simulator.py --uninstall` stops the schedule and keeps the logs and portfolios, and `python simulator.py --install` starts it again.

## Moving the data

Its data is `memory.json`, `feeds.json`, the `knowledge` folder and the search index. It warns you once when these pass 5 GB or the drive drops under 5 GB free (`STORAGE_WARN_BYTES` and `LOW_DISK_BYTES` in `amog/storage.py`). It doesn't move anything by itself: you choose the place with `/moveto <folder>`. It copies everything, compares each file byte by byte, switches over, and only then deletes the old copy. If anything goes wrong before the switch, the old data is left as it was. It won't overwrite existing data in the new folder.

The location is remembered in `data_location.txt`. If that drive is unplugged, the bot stops with a message when it starts, so it never begins with empty memory by mistake. The program and its voices stay in this folder.

## The code

`bot.py`, `gui.py`, `web.py` and `simulator.py` are small launchers, so the commands above and the scheduled market watch stay the same. The code is in `amog/`:

| Where | What |
|---|---|
| `amog/assistant/` | The assistant: `core.py` handles each message, `conversation.py` talks to the model, `toolbox.py` runs its tools, `profile.py` says what a guest may do |
| `amog/config.py`, `llm.py`, `storage.py` | Settings, calls to Ollama, where the data lives |
| `amog/commands.py`, `change_requests.py`, `patterns.py`, `translation.py` | Understanding messages in any language, and replying in them |
| `amog/research.py`, `knowledge.py`, `market.py`, `verification.py` | The web and official figures, your files, prices, checking answers against sources |
| `amog/simulator.py`, `technical.py`, `dashboard.py`, `stock_chart.py` | Practice portfolios, technical analysis, graphs, charts |
| `amog/speech.py`, `amog/desktop/`, `amog/web/`, `amog/pages/` | Voices, the desktop window, the web server and its guest links, the HTML pages |

In Task Manager's **Details** tab, AMOG shows as **AMOG.exe** (the web server), **AMOG Window.exe** and **AMOG Market Watch.exe**. Its **Processes** tab still says Python: that label is inside the program file, and changing it would break Python's signature, which Smart App Control requires. These are renamed copies of Python in the `runtime` folder, about 14 MB, made automatically and made again after a Python upgrade. After upgrading Python, also run `python simulator.py --install` so the scheduled market watch uses the new copy. If the copies can't be made or run, AMOG just runs under plain Python. `python web.py` from a terminal also leaves a small `python.exe` waiting in that terminal: end **AMOG.exe**, and that goes too. `python bot.py` and the other commands still show as Python.

`python -m tests` runs every self-check, with no Ollama or internet needed. `python -m ruff check .` and `python -m ruff format .` check the code style, set in `pyproject.toml` (install it with `python -m pip install ruff`).

## Notes

- **"Learning" here means memory, not retraining.** Facts you teach are stored in `memory.json` and given to the model at the start of every conversation, which is fast and works well for basic things. You can open that file and edit it by hand.
- **Pick the model that fits your graphics card (VRAM).** Set it before running, e.g. `$env:OLLAMA_MODEL="gpt-oss:20b"` (Windows PowerShell, the default in Windows Terminal), `set OLLAMA_MODEL=gpt-oss:20b` (Windows Command Prompt) or `export OLLAMA_MODEL=gpt-oss:20b` (Mac/Linux), after an `ollama pull` of the same name. The setting lasts only for that terminal window:

  | VRAM | Model | Notes |
  |---|---|---|
  | 8-12 GB | `gemma4:12b` (default) | Best small all-rounder; leaves room for a long context on a 12 GB card |
  | 16 GB | `gpt-oss:20b` | Fast mixture-of-experts model with adjustable reasoning |
  | 24 GB | `qwen3.8:27b` | Best overall for one consumer GPU; `qwen3.6:27b` is the older, more independently benchmarked version |
  | 32 GB | `qwen3.8:27b` with `OLLAMA_NUM_CTX=32768` | Spare memory goes to a longer context |
  | 80 GB | `gpt-oss:120b` | Largest model that fits on a single GPU |

  If a model is slow or the GPU runs out of memory, drop to the next row down or lower `OLLAMA_NUM_CTX` (default 16384).

- **Share the work between the GPU and RAM.** Set `OLLAMA_NUM_GPU` to the number of model layers to keep on the GPU, e.g. `$env:OLLAMA_NUM_GPU="36"`; the rest run from RAM on the CPU. `gemma4:12b` has 48 layers. Fewer layers on the GPU frees graphics memory but makes replies slower. To check the effect, watch "Dedicated GPU memory" in Task Manager > Performance > GPU (`ollama ps` can wrongly show "100% GPU" for a split). On a 12 GB card, 48 layers use about 10.6 GB, 36 about 8.9 GB and 24 about 7.2 GB. Leave it unset to let Ollama decide.
- **Check that your Radeon card is being used.** While the bot is answering, run `ollama ps` in another terminal: the Processor column should say GPU. If it says CPU, update your Radeon driver (Ollama needs a ROCm v7 / HIP7-capable driver on Windows).
- **Simple messages get instant answers; harder ones get thinking time.** The model only reasons silently first when a message looks hard (why, explain, compare, calculate, code, a math expression, or over 300 characters), so those replies take a few seconds to start.
- **News sources** live in `feeds.json`. Any site that offers an RSS feed works.
- Some news sites block automated article downloads. Headlines from RSS always work; `/read` may fail on those sites.

## Credits

AMOG was made by Ozan, with the help of Claude, an AI assistant made by Anthropic, which helped design and write the code.
