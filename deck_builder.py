"""Support Card Deck Builder grounded in Uma Musume Global knowledge base.

Usage:
  python deck_builder.py --uma "Gold Ship"
  python deck_builder.py --from-screen
"""
import argparse
import json
import os
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from capture import capture_window, find_game_window

load_dotenv()
console = Console()

BASE_DIR = Path(__file__).parent
KNOWLEDGE_FILE = BASE_DIR / "deck_knowledge.json"
MY_CARDS_FILE = BASE_DIR / "my_cards.json"


class RecommendedCard(BaseModel):
    slot: int = Field(description="Deck slot 1-5 for owned cards, or 6 for Friend Borrow.")
    card_name: str
    card_type: str = Field(description="Speed, Stamina, Power, Guts, Wit, or Friend.")
    source: str = Field(description="'Owned' or 'Friend Borrow'")
    reason: str = Field(description="Why this card fits the Uma.")


class DeckPlan(BaseModel):
    uma_name: str
    distance_category: str = Field(description="Sprint, Mile, Medium, or Long.")
    running_style: str = Field(description="Front, Pace, Late, or End.")
    target_ratio: str = Field(description="e.g. '3 Speed, 2 Stamina, 1 Wit'")
    cards: List[RecommendedCard] = Field(min_length=6, max_length=6)
    overall_strategy: str


def build_deck(uma_name: Optional[str] = None, from_screen: bool = False) -> DeckPlan:
    knowledge = json.loads(KNOWLEDGE_FILE.read_text(encoding="utf-8"))
    owned = json.loads(MY_CARDS_FILE.read_text(encoding="utf-8")) if MY_CARDS_FILE.exists() else {"owned_cards": []}

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set.")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=20000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    primary = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    models = [primary] + [
        m for m in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.7-flash")
        if m != primary
    ]

    contents: list = []
    if from_screen:
        title_hint = os.getenv("WINDOW_TITLE", "Umamusume")
        rect = find_game_window(title_hint)
        if rect is None:
            raise RuntimeError(f"Could not find game window '{title_hint}'.")
        screenshot = capture_window(rect)
        contents.append(screenshot)
        target_desc = "Identify the selected Uma Musume from the attached screenshot."
    else:
        target_desc = f"Target Uma Musume: {uma_name}"

    prompt = (
        f"{target_desc}\n\n"
        "Use the following Global Meta Knowledge Base and the player's Owned Cards inventory to build the optimal 6-card deck "
        "(Slots 1-5 from Owned Cards when possible, and Slot 6 as the best MLB SSR Friend Borrow).\n"
        "Remember: MLB (lb=4) SRs usually beat 0LB-1LB SSRs.\n\n"
        f"KNOWLEDGE BASE:\n{json.dumps(knowledge, indent=2)}\n\n"
        f"PLAYER OWNED CARDS:\n{json.dumps(owned, indent=2)}\n"
    )
    contents.insert(0, prompt)

    last_err = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction="You are an expert Uma Musume: Pretty Derby (Global) deck builder. Output a strict 6-card Career deck.",
                    response_mime_type="application/json",
                    response_schema=DeckPlan,
                    temperature=0.2,
                ),
            )
            return DeckPlan.model_validate_json(response.text)
        except Exception as exc:
            last_err = exc
            if any(c in str(exc) for c in ("503", "504", "429", "404", "500", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out")):
                console.print(f"[yellow]Model '{model}' unavailable, switching...[/yellow]")
                continue
            raise
    raise RuntimeError(f"All Gemini models unavailable: {last_err}")


def render_deck(plan: DeckPlan) -> None:
    table = Table(title=f"Recommended Deck for {plan.uma_name} ({plan.distance_category} / {plan.running_style})")
    table.add_column("Slot", justify="center", style="cyan")
    table.add_column("Card", style="bold white")
    table.add_column("Type", style="magenta")
    table.add_column("Source", style="green")
    table.add_column("Reason", style="italic")

    for c in plan.cards:
        table.add_row(str(c.slot), c.card_name, c.card_type, c.source, c.reason)

    console.print(table)
    console.print(Panel(f"[bold]Ratio:[/bold] {plan.target_ratio}\n[bold]Strategy:[/bold] {plan.overall_strategy}", border_style="cyan"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an optimal Uma Musume Support Card deck.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--uma", type=str, help="Name of the Uma Musume (e.g. 'Gold Ship').")
    group.add_argument("--from-screen", action="store_true", help="Detect the Uma from the live game window.")
    args = parser.parse_args()

    plan = build_deck(uma_name=args.uma, from_screen=args.from_screen)
    render_deck(plan)


if __name__ == "__main__":
    main()
