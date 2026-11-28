"""Re-reading a scan with the player's note about what the previous reading got wrong."""

from dataclasses import dataclass
from typing import Any

from app.cards import card_code


@dataclass(frozen=True)
class Correction:
    previous: str  # the earlier reading, as compact text
    note: str  # what the player says is wrong


def correction_content(c: Correction | None, subject: str) -> list[dict[str, Any]]:
    """Content blocks appended after the photos when re-reading with a player's note."""
    if c is None:
        return []
    text = (
        f"Your earlier reading of {subject}:\n{c.previous}\n\n"
        "The player checked it against the real cards and says:\n"
        f"<player_note>\n{c.note.strip()}\n</player_note>\n\n"
        "Read the photos again. Trust the player's note about what is actually there, keep the "
        "parts of your earlier reading the note doesn't contradict, and return the complete "
        "corrected reading."
    )
    return [{"type": "text", "text": text}]


def _codes(cards: list[dict[str, Any]]) -> str:
    from app.cards import Card

    return " ".join(card_code(Card(rank=c["rank"], suit=c.get("suit"))) for c in cards) or "(none)"


def summarize_hand(reading: dict[str, Any]) -> str:
    return f"Cards on the rack, left to right: {_codes(reading.get('cards', []))}"


def summarize_board(reading: dict[str, Any]) -> str:
    def team(label: str, cards: dict[str, Any]) -> list[str]:
        melds = [f"{m['kind']} [{_codes(m['cards'])}]" for m in cards.get("open_melds", [])]
        piles = [
            f"{p['category']} (top {_codes([p['top_card']]) if p.get('top_card') else 'unreadable'})"
            for p in cards.get("scoring_piles", [])
        ]
        return [
            f"{label} open melds: " + ("; ".join(melds) or "none"),
            f"{label} scoring piles: " + ("; ".join(piles) or "none"),
            f"{label} red-three pile: " + ("yes" if cards.get("red_three_pile") else "no"),
        ]

    lines = team("Team A", reading.get("team_a", {})) + team("Team B", reading.get("team_b", {}))
    for i, u in enumerate(reading.get("unassigned", [])):
        lines += team(f"Unassigned cluster U{i} ({u.get('location', '')})", u)
    return "\n".join(lines)
