"""The desktop window."""

import io
import math
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from amog import formatting, llm, speech
from amog.assistant.core import Bot
from amog.desktop import reply_view, wave, widgets
from amog.desktop.theme import ACCENT, BG, CHAT_WIDTH, DIM, EDGE, FONT, PANEL, TEXT, YOU_BUBBLE

try:
    from PIL import Image, ImageTk  # to show web pictures: Tk alone can't open JPEG or WebP
except ImportError:
    Image = ImageTk = None  # pictures then show as links, like in the terminal

WAVE_KEY_STEP = 20
STATUS_LABELS = {"idle": "Online", "thinking": "Thinking…", "speaking": "Speaking…", "loading": "Starting up…"}
out = queue.Queue()  # items are (tag, text); safe to fill from the worker thread


def new_reply(history, before):
    """The assistant reply added since `before` was the last history entry, or None."""
    last = history[-1] if history else None
    return last["content"] if last is not None and last is not before and last["role"] == "assistant" else None


class QueueWriter:
    """Stands in for sys.stdout so the bot's print() calls land in the window."""

    def write(self, s):
        out.put(("bot", s[5:] if s.startswith("bot> ") else s))

    def flush(self):
        pass


class WaveHandle:
    """The bar that resizes the wave. At zero the wave and the title hide, giving the conversation their room."""

    def __init__(self, root, orb, title, status):
        self.root, self.orb, self.title, self.status = root, orb, title, status
        self.saved = wave.load_wave()  # your dragged size, or None to follow the window
        self.press, self.start = None, 0
        self.bar = bar = tk.Canvas(
            root, height=14, bg=BG, highlightthickness=0, cursor="sb_v_double_arrow", takefocus=1
        )
        bar.bind("<Configure>", lambda e: self.paint(DIM))
        bar.bind("<Button-1>", self.on_press)
        bar.bind("<B1-Motion>", self.on_drag)
        bar.bind("<ButtonRelease-1>", lambda e: wave.save_wave(self.saved))
        bar.bind("<Double-Button-1>", self.reset)
        bar.bind("<Up>", lambda e: self.by_key(self.height() - WAVE_KEY_STEP))
        bar.bind("<Down>", lambda e: self.by_key(self.height() + WAVE_KEY_STEP))
        bar.bind("<Home>", lambda e: self.by_key(0))
        bar.bind("<End>", lambda e: self.by_key(root.winfo_height() // 2))
        for event, color in (("<Enter>", ACCENT), ("<Leave>", DIM), ("<FocusIn>", ACCENT), ("<FocusOut>", DIM)):
            bar.bind(event, lambda e, c=color: self.paint(c))

    def height(self):
        return wave.wave_height(self.saved, self.root.winfo_height())

    def fit(self):
        height = self.height()
        if height and int(self.orb.cget("height")) != height:
            self.orb.config(height=height)
        if height and not self.orb.winfo_manager():
            self.title.pack(before=self.status)
            self.orb.pack(fill="x", before=self.title)
        elif not height and self.orb.winfo_manager():
            self.orb.pack_forget()
            self.title.pack_forget()

    def resize(self, height):
        self.saved = max(0, min(height, self.root.winfo_height() // 2))
        self.fit()

    def on_press(self, event):
        self.press, self.start = event.y_root, self.height()

    def on_drag(self, event):
        if self.press is not None:  # measured on the screen, because the bar itself moves while dragging
            self.resize(self.start + event.y_root - self.press)

    def reset(self, event=None):
        self.saved, self.press = None, None  # also ends the drag, so a wiggle can't undo the reset
        self.fit()
        wave.save_wave(None)

    def by_key(self, height):
        self.resize(height)
        wave.save_wave(self.saved)
        return "break"

    def paint(self, color):
        middle = self.bar.winfo_width() / 2
        self.bar.delete("all")
        self.bar.create_line(middle - 22, 7, middle + 22, 7, fill=color, width=3, capstyle="round")


class App:
    def __init__(self):
        self.bot = Bot()
        self.voice_on = True
        self.loading = {"model": True, "voices": True}  # the loading screen stays up until both are False
        self.ready = False
        self.phase = 0.0
        self.reply = ""  # what's arrived of the reply being shown, drawn again as each piece comes
        self.photos = []  # pictures shown in the conversation; Tk drops images nobody keeps a reference to
        self.send_center = self.add_center = (0, 0, 0)  # set properly by draw_pill() once the pill has a size
        self.send_color = None
        self.start_loading()
        self.build_window()
        self.build_hero()
        self.build_controls()
        self.handle = WaveHandle(self.root, self.orb, self.title, self.status)
        self.handle.bar.pack(fill="x", pady=(0, 4))
        self.build_conversation()
        self.build_message_box()
        self.root.bind("<Configure>", lambda e: self.handle.fit() if e.widget is self.root else None, add="+")
        self.handle.fit()
        # Loading screen over the conversation; tick() removes it and unlocks the message box when ready.
        self.splash = tk.Label(self.body, bg=BG, fg=DIM, font=(FONT, 12), justify="center")
        self.splash.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.entry.config(state="disabled")
        self.entry.bind("<Return>", self.send)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if Image:
            self.bot.on_image = self.show_image

    def start_loading(self):
        def load(part, job):
            try:
                job()
            finally:
                self.loading[part] = False  # even on an error, so the window never stays locked

        threading.Thread(target=load, args=("model", llm.warm_up), daemon=True).start()

        # Load every voice now (downloading missing ones) so the first spoken reply isn't delayed.
        def load_voices():
            for name, _ in speech.VOICES.values():
                speech.load_voice(name)

        threading.Thread(target=load, args=("voices", load_voices), daemon=True).start()

    def build_window(self):
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on Windows high-DPI screens
        except Exception:
            pass
        self.root = root = tk.Tk()
        root.title("AMOG")
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = int(screen_w * 0.6), int(screen_h * 0.85)  # start large enough to read, sized to this screen
        root.geometry(f"{w}x{h}+{(screen_w - w) // 2}+{(screen_h - h) // 3}")
        root.minsize(640, 480)
        root.configure(bg=BG)
        try:
            import ctypes

            root.update()  # the window must exist before Windows can restyle its title bar
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)  # dark title bar
        except Exception:
            pass

    def build_hero(self):
        """The animated entity across the top, the name and status centred under it."""
        self.orb = tk.Canvas(
            self.root, height=300, bg=BG, highlightthickness=0
        )  # WaveHandle resizes it with the window
        self.orb.pack(fill="x")
        self.title = tk.Label(self.root, text="AMOG", bg=BG, fg=TEXT, font=(FONT, 22, "bold"))
        self.title.pack()
        self.status = tk.Label(self.root, text="", bg=BG, fg=DIM, font=(FONT, 10))
        self.status.pack(pady=(0, 10))

    def build_controls(self):
        """Voice switch and playback buttons for the spoken reply, centred under the status."""
        controls = tk.Frame(self.root, bg=BG)
        controls.pack(pady=(0, 4))
        self.buttons = {}
        for key, label, command in (
            ("voice", "♪ Voice on", self.toggle_voice),
            ("back", "⏪ Back", lambda: speech.control("back")),
            ("pause", "⏸ Pause", lambda: speech.control("pause")),
            ("skip", "⏩ Skip", lambda: speech.control("skip")),
            ("stop", "■ Stop", speech.stop_speech),
            (
                "replay",
                "↻ Replay",
                lambda: speech.speak(speech.playback.last_spoken) if speech.playback.last_spoken else None,
            ),
            ("graphs", "▦ Graphs", lambda: self.run_command("/dashboard")),
        ):
            self.buttons[key] = widgets.flat_button(controls, label, command)
            self.buttons[key].pack(side="left", padx=3)

    def build_conversation(self):
        """Plain text from AMOG, your messages in warm bubbles on the right."""
        self.body = tk.Frame(self.root, bg=BG)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Vertical.TScrollbar",
            background=PANEL,
            troughcolor=BG,
            bordercolor=BG,
            arrowcolor=BG,
            lightcolor=PANEL,
            darkcolor=PANEL,
            gripcount=0,
            arrowsize=6,
        )
        style.map("Vertical.TScrollbar", background=[("active", EDGE)])
        self.log = log = tk.Text(
            self.body,
            wrap="word",
            state="disabled",
            bg=BG,
            fg=TEXT,
            font=(FONT, 11),
            relief="flat",
            bd=0,
            padx=8,
            pady=8,
            highlightthickness=0,
            selectbackground=EDGE,
            spacing2=3,
            height=1,  # ask for little height and grow to fill, so shrinking the window never squeezes it out
        )
        bar = ttk.Scrollbar(self.body, command=log.yview)
        log.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        log.pack(side="left", fill="both", expand=True)
        log.tag_config("you", justify="right", rmargin=4, spacing1=16, spacing3=6)  # holds your message bubbles
        log.tag_config("bot", foreground=TEXT, lmargin1=4, lmargin2=4, rmargin=60, spacing1=8, spacing3=2)
        log.tag_config("you_copy", justify="right", rmargin=8, spacing1=2)
        log.tag_config("bot_copy", lmargin1=4, spacing1=2, spacing3=6)
        log.tag_config("caption", foreground=DIM, font=(FONT, 9), lmargin1=8, lmargin2=8, spacing3=6)
        reply_view.setup(log)
        log.mark_set("reply_start", "end-1c")
        log.mark_gravity("reply_start", "left")

    def build_message_box(self):
        """A rounded pill with a round send button inside."""
        self.pill = pill = tk.Canvas(self.root, height=56, bg=BG, highlightthickness=0)
        pill.pack(side="bottom", fill="x", pady=(8, 18))
        # Packed after the message box so that, when space runs out, Tk trims the conversation, not the box.
        self.body.pack(fill="both", expand=True)
        self.entry = tk.Entry(
            pill,
            bg=PANEL,
            fg=TEXT,
            insertbackground=ACCENT,
            relief="flat",
            bd=0,
            font=(FONT, 12),
            disabledbackground=PANEL,
            disabledforeground=DIM,
        )
        self.entry_item = pill.create_window(0, 28, anchor="w", window=self.entry)
        pill.bind("<Configure>", self.draw_pill)
        pill.bind("<Button-1>", self.on_pill_click)
        pill.bind(
            "<Motion>",
            lambda e: pill.config(
                cursor="hand2" if self.over(self.send_center, e) or self.over(self.add_center, e) else ""
            ),
        )

    def draw_pill(self, event=None):
        """Lay the pill out again for the current width (runs on every resize)."""
        pill = self.pill
        h = pill.winfo_height()
        gutter = max(18, (self.root.winfo_width() - CHAT_WIDTH) // 2)
        x1, x2 = gutter, pill.winfo_width() - gutter
        unlocked = self.entry["state"] == "normal"
        pill.delete("shape")
        color = ACCENT if unlocked else EDGE  # the send button dims while AMOG is busy
        pill.create_image(x1, 0, anchor="nw", image=widgets.pill_image(x2 - x1, h, color), tags=("shape", "send_bg"))
        self.send_color = color
        self.send_center = (x2 - h / 2, h / 2, h / 2 - 8)
        pill.create_text(x2 - h / 2 + 1, h / 2, text="➤", fill=BG, font=(FONT, 13, "bold"), tags="shape")
        self.add_center = (x1 + h / 2 + 1, h / 2, h / 2 - 8)
        add_color = TEXT if unlocked else EDGE
        pill.create_text(
            self.add_center[0], self.add_center[1] - 1, text="+", fill=add_color, font=(FONT, 20), tags=("shape", "add")
        )
        pill.tag_lower("shape")
        pill.coords(self.entry_item, x1 + h - 4, h / 2)  # the + sits to the left of the text
        pill.itemconfig(self.entry_item, width=max(50, x2 - x1 - 2 * h + 4))
        self.body.pack_configure(padx=gutter)  # keep the conversation in the same centred column

    @staticmethod
    def over(center, event):
        x, y, radius = center
        return math.hypot(event.x - x, event.y - y) <= radius

    def on_pill_click(self, event):
        if self.over(self.send_center, event):
            self.send()
        elif self.over(self.add_center, event):
            self.open_document()

    def add_copy_link(self, text, tag):
        """A small 'Copy' link on its own line that puts `text` on the clipboard."""
        link = tk.Label(self.log, text="Copy", bg=BG, fg=DIM, font=(FONT, 9), cursor="hand2")

        def copy(event):
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            link.config(text="Copied ✓", fg=ACCENT)
            link.after(1500, lambda: link.config(text="Copy", fg=DIM))

        link.bind("<Button-1>", copy)
        link.bind("<Enter>", lambda e: link.config(fg=TEXT) if link.cget("text") == "Copy" else None)
        link.bind("<Leave>", lambda e: link.config(fg=DIM) if link.cget("text") == "Copy" else None)
        start = self.log.index("end-1c")
        self.log.window_create("end", window=link)
        self.log.insert("end", "\n")
        self.log.tag_add(tag, start, "end-1c")

    def show_image(self, data, title, source):
        """Called by the bot (worker thread) with a downloaded picture: shrink it and queue it for the window."""
        try:
            picture = Image.open(io.BytesIO(data))
            picture.thumbnail((520, 360))  # fit the conversation column
            picture = picture.convert("RGB")
        except Exception:  # not a picture Pillow can read (or a broken file): let the bot try the next one
            return False
        out.put(("image", (picture, f"{title} · {source}")))
        return True

    def toggle_voice(self):
        self.voice_on = not self.voice_on
        self.buttons["voice"].config(text="♪ Voice on" if self.voice_on else "♪ Voice off")
        if not self.voice_on:
            speech.stop_speech()

    def show_bubble(self, text):
        """Your message: a bubble that fits its text, sitting on the right."""
        start = self.log.index("end-1c")
        bubble = tk.Label(
            self.log,
            text=text,
            bg=YOU_BUBBLE,
            fg=TEXT,
            font=(FONT, 11),
            padx=14,
            pady=8,
            wraplength=520,
            justify="left",
        )
        self.log.window_create("end", window=bubble)
        self.log.insert("end", "\n")
        self.log.tag_add("you", start, "end-1c")
        self.add_copy_link(text, "you_copy")

    def draw_reply(self):
        """Draw the reply so far again: a piece arriving can finish a **bold** begun in the last one."""
        self.log.delete("reply_start", "end-1c")
        reply_view.show(self.log, self.reply)

    def pump(self):
        """Move queued text into the window (runs on the UI thread)."""
        log = self.log
        reply_grew = False
        while True:
            try:
                tag, s = out.get_nowait()
            except queue.Empty:
                break
            log.config(state="normal")
            if tag == "bot":
                if not self.reply:
                    log.mark_set("reply_start", "end-1c")
                self.reply += s
                reply_grew = True
                continue
            if reply_grew:
                self.draw_reply()
                reply_grew = False
            self.reply = ""
            if tag == "quit":
                self.close()
                return
            if tag == "done":
                self.entry.config(state="normal")
                self.entry.focus()
                log.config(state="disabled")
                continue
            if tag == "you":
                self.show_bubble(s.strip())
            elif tag == "copy":  # sent by work() once a reply is complete
                self.add_copy_link(formatting.plain_text(s), "bot_copy")
            elif tag == "image":
                picture, caption = s
                self.photos.append(ImageTk.PhotoImage(picture))
                log.insert("end", "\n", "bot")
                log.image_create("end", image=self.photos[-1], padx=4, pady=4)
                log.insert("end", f"\n{caption}\n", "caption")
            else:
                log.insert("end", s, tag)
            log.see("end")
            log.config(state="disabled")
        if reply_grew:
            log.config(state="normal")
            self.draw_reply()
            log.see("end")
            log.config(state="disabled")
        self.root.after(50, self.pump)

    def current_state(self):
        if not self.ready and not any(self.loading.values()):
            self.ready = True
            self.splash.place_forget()
            out.put(("done", ""))  # unlocks the message box, same as after a reply
        if not self.ready:
            text = "Waking up AMOG…\n\n" + "\n".join(
                f"{part.capitalize()}: {'loading…' if busy else 'ready ✓'}" for part, busy in self.loading.items()
            )
            if self.splash.cget("text") != text:
                self.splash.config(text=text)
            return "loading"
        if speech.playback.speaking:
            return "speaking"
        return "thinking" if self.entry["state"] == "disabled" else "idle"

    def tick(self):
        self.phase += 0.05
        state = self.current_state()
        if self.status.cget("text") != STATUS_LABELS[state]:
            self.status.config(text=STATUS_LABELS[state], fg=DIM if state == "idle" else ACCENT)
        pause_label = "▶ Resume" if speech.player["paused"] else "⏸ Pause"
        if self.buttons["pause"].cget("text") != pause_label:
            self.buttons["pause"].config(text=pause_label)
        if self.send_color != (ACCENT if self.entry["state"] == "normal" else EDGE):
            self.draw_pill()  # repaint the send button in its new color
        if self.orb.winfo_manager():  # no drawing while the wave is closed
            wave.draw_entity(self.orb, self.phase, state)
        self.root.after(33, self.tick)

    def work(self, text):
        """Run one bot command off the UI thread so the window never freezes."""
        before = self.bot.history[-1] if self.bot.history else None
        try:
            alive = self.bot.handle(text)
        except Exception as e:  # keep the window usable if a command crashes
            print(f"\nError: {e}")
            alive = True
        reply = new_reply(self.bot.history, before)
        if reply:
            out.put(("copy", reply))
        if reply and self.voice_on:
            speech.speak(reply)
        out.put(("done" if alive else "quit", ""))

    def send(self, event=None):
        text = self.entry.get().strip()
        if not text or self.entry["state"] == "disabled":
            return
        speech.stop_speech()
        self.entry.delete(0, "end")
        self.entry.config(state="disabled")
        out.put(("you", text + "\n"))
        threading.Thread(target=self.work, args=(text,), daemon=True).start()

    def run_command(self, command):
        if self.entry["state"] != "disabled":
            self.entry.delete(0, "end")
            self.entry.insert(0, command)
            self.send()

    def open_document(self):
        if self.entry["state"] == "disabled":
            return
        path = filedialog.askopenfilename(
            title="Open a document",
            filetypes=[
                ("Documents", "*.pdf *.docx *.txt *.md *.csv *.json *.log *.png *.jpg *.jpeg *.webp"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.run_command(f"/doc {path}")

    def close(self):
        speech.stop_speech()
        self.root.destroy()

    def run(self):
        print("Local bot ready. Type /help for commands.")
        self.entry.focus()
        self.pump()
        self.tick()
        self.root.mainloop()


def main():
    sys.stdout = QueueWriter()
    App().run()
