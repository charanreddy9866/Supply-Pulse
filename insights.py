"""AI insights: weekly operations report and donor appeal text.

The facts are always computed from the database first (queries.usage_summary / needs).
If SP_OPENAI_API_KEY is set, an LLM turns those facts into prose, and it is told to use
only the numbers it is given. Without a key, a deterministic template is used, so the
feature works offline and in tests.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime

from ..context import AppContext
from ..queries import needs, usage_summary

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You write short, practical updates for staff at a homeless shelter / food pantry. "
    "Use ONLY the numbers in the JSON you are given; never invent figures. "
    "Plain language, no hype, at most 150 words."
)


def _fmt_runout(iso: str | None) -> str:
    if not iso:
        return "no runout predicted"
    dt = datetime.fromisoformat(iso)
    return f"runs out around {dt.strftime('%a %b %d, %H:%M UTC')}"


def template_weekly_report(rows: list[dict], days: int) -> str:
    if not rows:
        return "No items are being tracked yet."
    lines = [f"Supply report for the last {days} days"]
    by_use = sorted(rows, key=lambda r: r["used"], reverse=True)
    top = [r for r in by_use if r["used"] > 0][:3]
    if top:
        lines.append(
            "Most used: " + ", ".join(f"{r['name']} ({r['used']})" for r in top) + "."
        )
    stockouts = [r for r in rows if r["stockouts"]]
    if stockouts:
        lines.append(
            "Ran out: "
            + ", ".join(f"{r['name']} ({r['stockouts']}x)" for r in stockouts)
            + ". Consider raising their minimum threshold."
        )
    urgent = [r for r in rows if r["status"] in ("out", "low", "runout_soon")]
    if urgent:
        lines.append("Needs attention now:")
        for r in urgent:
            when = "out now" if r["qty"] <= 0 else _fmt_runout(r["predicted_runout_at"])
            lines.append(f"- {r['name']}: {r['qty']} left of target {r['target_qty']}, {when}.")
    else:
        lines.append("All items are above their minimum levels.")
    return "\n".join(lines)


def template_donor_appeal(need_rows: list[dict]) -> str:
    if not need_rows:
        return "Thanks to you, our shelves are stocked right now. Check back soon!"
    top = need_rows[:5]
    items = ", ".join(f"{r['name'].lower()} ({r['needed']} {r['unit']})" for r in top)
    return (
        f"Here's what we need most right now: {items}. "
        "Donations can be dropped off at our front desk. Thank you for helping our neighbors."
    )


class InsightsService:
    def __init__(self, ctx: AppContext, client=None) -> None:
        self.ctx = ctx
        self._client = client

    @property
    def llm_enabled(self) -> bool:
        return bool(self._client or self.ctx.settings.openai_api_key)

    def _llm(self, instruction: str, facts: object) -> str | None:
        if not self.llm_enabled:
            return None
        try:
            if self._client is None:
                from openai import OpenAI

                self._client = OpenAI(api_key=self.ctx.settings.openai_api_key)
            resp = self._client.chat.completions.create(
                model=self.ctx.settings.openai_model,
                temperature=0.3,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"{instruction}\n\nDATA:\n{json.dumps(facts, default=str)}",
                    },
                ],
            )
            return resp.choices[0].message.content.strip()
        except Exception:
            log.exception("LLM call failed; falling back to template")
            return None

    def weekly_report(self, days: int = 7) -> dict:
        rows = usage_summary(self.ctx, days)
        text = self._llm(
            f"Write a {days}-day supply report: what was used most, what ran out, "
            "and what to restock or request first.",
            rows,
        )
        return {
            "days": days,
            "generated_by": "llm" if text else "template",
            "text": text or template_weekly_report(rows, days),
            "data": rows,
        }

    def donor_appeal(self) -> dict:
        rows = needs(self.ctx)
        facts = [
            {"item": r["name"], "needed": r["needed"], "unit": r["unit"], "status": r["status"]}
            for r in rows[:8]
        ]
        text = self._llm(
            "Write a warm 2-3 sentence social media post asking for donations of the most "
            "urgent items, most urgent first.",
            facts,
        )
        return {
            "generated_by": "llm" if text else "template",
            "text": text or template_donor_appeal(rows),
            "items": facts,
        }
