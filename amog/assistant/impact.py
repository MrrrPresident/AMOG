"""Linking events to markets, logging what that predicts, and scoring it later."""

import json
import re
from datetime import date, timedelta

from amog import config, llm, market, patterns, research, storage

PREDICTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "predictions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "event": {"type": "string"},
                    "symbol": {"type": "string"},
                    "direction": {"enum": ["up", "down"]},
                    "confidence": {"enum": ["low", "medium", "high"]},
                },
                "required": ["event", "symbol", "direction", "confidence"],
            },
        },
    },
    "required": ["predictions"],
}


class ImpactMixin:
    def market_impact(self, event=""):
        """Link world events to their possible effects on markets, from fresh news, sources and measured moves."""
        evidence, gap = [], False
        if event:
            found = self.web_results(f"{event} effect on stocks markets") or ""
            gap = found.startswith("No reputable finance source")
            evidence.append(found)
        else:
            for topic in ("world", "business"):
                items = self.headlines(topic)
                if items:
                    evidence.append(f"Today's {topic} headlines:\n{research.format_headlines(items)}")
        print("bot> Measuring how the markets have moved...")
        moves = market.market_snapshot()
        subject = f"Question: {event}" if event else "Pick the 3 events above most likely to matter to markets."
        self.ask(
            f"{subject}\n\n"
            + "\n\n".join(evidence)
            + "\n\nMeasured market moves (real data, use these exact numbers):\n"
            + (moves or "Market data could not be read, so don't state any market moves.")
            + "\n\nLink each event to its possible effects on stocks. For each one give:\n"
            "- Event: what happened, with its source and date\n"
            "- How it could reach markets: the mechanism, such as oil prices, interest rates, trade, demand, supply "
            "or regulation\n"
            "- Likely helped and likely hurt: which sectors or kinds of company, and in which direction\n"
            "- Confidence: low, medium or high, and why. High only if the mechanism is well established in the sources "
            "and the numbers fit; a dramatic headline or one day's move isn't enough\n"
            "- What the numbers show so far: look only at the sectors or assets the mechanism points to, and report "
            "every time span, both the moves that fit and those that go against it. Never use an unrelated sector's "
            "move as evidence. If nothing clearly fits, or the question is general rather than about a current event, "
            "say the numbers can't show a link. Markets move for many reasons at once, so a move doesn't prove this "
            "event caused it\n"
            "- What would prove this wrong\n"
            "These are possibilities, not predictions. Only name a specific company if a source above does.",
            think=True,
            tools=not self.document,
            evidence="\n\n".join(evidence + [moves]),
        )
        if gap:
            print(patterns.FINANCE_CAUTION)
        self.log_predictions(event)

    def log_predictions(self, event):
        """Record the directions an /impact answer implies, so /scorecard can later compare them with what happened."""
        if not self.profile.personal:  # the prediction log is the owner's
            return
        last = self.history[-1] if self.history else None
        # "If oil rose..." is a thought experiment, with nothing to score.
        if (
            not last
            or last["role"] != "assistant"
            or not last["content"]
            or re.search(r"(?i)\b(?:would|could|if|hypothetical)\b", event)
        ):
            return
        prompt = (
            "From this analysis, list each clear claim that a current event will push one of these markets up or down: "
            f"{', '.join(market.MARKET_WATCH)}. Use only those symbols, and skip anything vague. "
            f"Use the confidence the analysis gives (low, medium or high).\n\n{last['content']}"
        )
        answer = llm.ask_model_json(prompt, PREDICTIONS_SCHEMA, timeout=300)
        found = answer.get("predictions") if isinstance(answer, dict) else None
        if not isinstance(found, list):
            return
        sp500 = None
        saved = 0
        for claim in found:
            symbol = str(claim.get("symbol", ""))
            if (
                symbol not in market.MARKET_WATCH
                or claim.get("direction") not in ("up", "down")
                or claim.get("confidence") not in ("low", "medium", "high")
            ):
                continue  # the model's output isn't trusted to be well formed
            try:
                price = market.stock_history(symbol)[2][-1]
                sp500 = (
                    sp500 or market.stock_history("^GSPC")[2][-1]
                )  # once: every claim here starts from the same moment
            except market.DATA_ERRORS:
                continue  # without a starting price it can't ever be scored
            record = {
                "made": date.today().isoformat(),
                "due": (date.today() + timedelta(days=config.SCORE_AFTER_DAYS)).isoformat(),
                "event": str(claim.get("event", ""))[:200],
                "symbol": symbol,
                "direction": claim["direction"],
                "confidence": claim["confidence"],
                "price": price,
                "sp500": sp500,
            }
            with (storage.DATA_DIR / "predictions.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            saved += 1
        if saved:
            print(
                f"bot> Logged {saved} prediction(s). /scorecard will check them after {config.SCORE_AFTER_DAYS} days."
            )

    def scorecard(self):
        """Compare logged predictions that have come due with what the markets actually did."""
        path = storage.DATA_DIR / "predictions.jsonl"
        records = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    records.append(json.loads(line))
                except ValueError:
                    pass  # one damaged line mustn't lose the rest
        if not records:
            print("bot> No predictions logged yet. Use /impact, then check back in a month.")
            return
        today = date.today().isoformat()
        due = [r for r in records if r["due"] <= today]
        wins, histories, unscored = {}, {}, 0
        for record in due:
            try:
                for symbol in (record["symbol"], "^GSPC"):
                    histories.setdefault(symbol, market.stock_history(symbol))
                moved = market.price_on(histories[record["symbol"]], record["due"]) / record["price"] - 1
                overall = market.price_on(histories["^GSPC"], record["due"]) / record["sp500"] - 1
            except market.DATA_ERRORS:
                unscored += 1
                continue
            # A sector is judged against the whole market: in a rising market nearly everything goes up.
            change = moved - overall if record["symbol"].startswith("XL") else moved
            right = change > 0 if record["direction"] == "up" else change < 0
            result = wins.setdefault(record["confidence"], [0, 0])
            result[0] += right
            result[1] += 1
        print(f"bot> {len(records)} prediction(s) logged, {len(records) - len(due)} not due yet.")
        for level in ("high", "medium", "low"):
            if level in wins:
                right, total = wins[level]
                print(f"  {level.capitalize()} confidence: {right} of {total} right ({right / total:.0%})")
        total = sum(t for _, t in wins.values())
        if total:
            right = sum(r for r, _ in wins.values())
            print(f"  Overall: {right} of {total} right ({right / total:.0%}). A coin flip would get about 50%.")
            if total < 30:
                print("  That's too few to mean much: wait for at least 30 before reading anything into it.")
        if unscored:
            print(f"  {unscored} couldn't be checked because the market data wasn't available.")
