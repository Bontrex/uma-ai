"""Interactive coordinate calibrator for Uma Musume PC window.

Run this while Uma Musume is open on screen. Hover your mouse over each
requested button and press SPACE to record its window-relative (0.0-1.0)
coordinates into `coords.json`. Press S to skip a button, or ESC to save & quit.
"""
import json
import os
import time
from pathlib import Path

import keyboard
import pyautogui
from dotenv import load_dotenv
from rich.console import Console

from capture import find_game_window, list_visible_windows
from controller import COORDS_FILE, DEFAULT_COORDS

load_dotenv()
console = Console()


def main() -> None:
    title_hint = os.getenv("WINDOW_TITLE", "Umamusume")
    rect = find_game_window(title_hint)
    if rect is None:
        console.print(f"[red]Could not find window containing '{title_hint}'.[/red]")
        console.print("Visible windows:", list_visible_windows())
        return

    console.print(
        f"[green]Found window:[/green] '{rect.title}' "
        f"({rect.width}x{rect.height} at {rect.left},{rect.top})"
    )
    console.print("Controls: [bold cyan]SPACE[/bold cyan] = capture | [bold yellow]S[/bold yellow] = skip | [bold red]ESC[/bold red] = save & exit\n")

    coords = dict(DEFAULT_COORDS)
    if COORDS_FILE.exists():
        try:
            coords.update(json.loads(COORDS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass

    for name in DEFAULT_COORDS.keys():
        console.print(f"Hover over [bold magenta]{name}[/bold magenta] and press SPACE...")
        while True:
            if keyboard.is_pressed("esc"):
                COORDS_FILE.write_text(json.dumps(coords, indent=2), encoding="utf-8")
                console.print(f"\n[green]Saved calibrated coordinates to {COORDS_FILE}[/green]")
                return
            if keyboard.is_pressed("s"):
                console.print(f"  [yellow]Skipped {name}[/yellow]")
                time.sleep(0.3)
                break
            if keyboard.is_pressed("space"):
                mx, my = pyautogui.position()
                rel_x = round((mx - rect.left) / rect.width, 4)
                rel_y = round((my - rect.top) / rect.height, 4)
                coords[name] = [rel_x, rel_y]
                console.print(f"  [green]Recorded {name} -> ({rel_x}, {rel_y})[/green]")
                time.sleep(0.35)
                break
            time.sleep(0.05)

    COORDS_FILE.write_text(json.dumps(coords, indent=2), encoding="utf-8")
    console.print(f"\n[green]All done! Saved to {COORDS_FILE}[/green]")


if __name__ == "__main__":
    main()
