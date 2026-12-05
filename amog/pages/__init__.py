"""The HTML of AMOG's pages, kept as real files so editors can check them."""

from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    return (HERE / name).read_text(encoding="utf-8")


def _app_page(name):
    return load(name).replace("/*BASE_STYLE*/", load("base.css")).replace("<!--APP_LINKS-->", load("app_links.html"))


LOGIN_PAGE = _app_page("login.html")
CHAT_PAGE = _app_page("chat.html")
GUEST_PAGE = _app_page("guest.html")
