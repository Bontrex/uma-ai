import argparse
import os
import time
from pathlib import Path

import keyboard
from dotenv import load_dotenv
from PIL import Image
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from brain import UmaBrain
from capture import (
    WindowRect,
    capture_window,
    detect_fullscreen_mv_action,
    detect_lessons_badge_action,
    detect_selected_training,
    find_game_window,
    has_pal_recreation_badge,
    is_complete_career_hub,
    is_training_select_screen,
    list_visible_windows,
)
from controller import GameController
from logger import SessionLogger

load_dotenv()
console = Console()


def render_decision(decision, action_log: str, auto_mode: bool, saved_img: Path | None = None) -> None:
    mode_tag = "[bold red]AUTOPILOT[/bold red]" if auto_mode else "[bold cyan]ADVISOR (DRY RUN)[/bold cyan]"
    state = decision.observed_state

    action_str = decision.action
    if decision.action == "pick_event_choice":
        action_str += f" (Choice {decision.choice_index} of {decision.total_choices})"

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_row("Mode:", mode_tag)
    if decision.model_used:
        table.add_row("Model:", f"[cyan]{decision.model_used}[/cyan]")
    table.add_row("Screen:", f"[bold]{state.screen_type}[/bold]")
    table.add_row("Turn / Goal:", state.turn_info)
    table.add_row("Energy:", f"{state.energy_percent}%" if state.energy_percent is not None else "n/a")
    table.add_row("Mood:", state.mood)
    table.add_row("Stats:", state.stats_summary)
    table.add_row("Action:", f"[bold green]{action_str}[/bold green] (conf: {decision.confidence:.2f})")
    table.add_row("Execution:", action_log)
    if saved_img is not None:
        table.add_row("Logged Img:", str(saved_img.relative_to(Path(__file__).parent)))
    table.add_row("Reasoning:", f"[italic]{decision.reasoning}[/italic]")

    console.print(Panel(table, title="Uma Musume Gemini AI (Our Grand Concert)", border_style="bright_magenta"))


def scan_training_batch(
    brain: UmaBrain,
    controller: GameController,
    rect: WindowRect,
    initial_screenshot: Image.Image,
) -> tuple:
    """Preview all 5 trainings without ever double-clicking the initially selected one."""
    all_tabs = [
        ("speed", "train_speed"),
        ("stamina", "train_stamina"),
        ("power", "train_power"),
        ("guts", "train_guts"),
        ("wit", "train_wit"),
    ]
    already_selected = detect_selected_training(initial_screenshot)
    previews = {already_selected: initial_screenshot}

    # Only click the OTHER 4 unselected trainings once each
    last_selected = already_selected
    for label, action_name in all_tabs:
        if label == already_selected:
            continue
        controller.perform_action(action_name, rect)
        time.sleep(0.28)
        previews[label] = capture_window(rect)
        last_selected = label

    decision = brain.decide_training_batch(previews)
    e_pct = decision.observed_state.energy_percent
    if e_pct is not None and e_pct < 35 and decision.action == "train_wit" and "rainbow" not in decision.reasoning.lower():
        decision.action = "back"
        decision.reasoning = f"[Low-Energy Guardrail: {e_pct}% Energy -> backing out for Light Hello Recreation / Rest instead of filler Wit] " + decision.reasoning

    last_action_name = f"train_{last_selected}"
    if decision.action != last_action_name and decision.action.startswith("train_"):
        controller.perform_action(decision.action, rect)
        time.sleep(0.22)
    action_log = controller.perform_action(decision.action, rect)
    return decision, action_log, previews


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini AI agent for Uma Musume (Global PC - Our Grand Concert)")
    parser.add_argument("--auto", action="store_true", help="Enable mouse clicking (default is Advisor/Dry-Run mode).")
    parser.add_argument("--interval", type=float, default=1.8, help="Seconds between actions in --auto mode.")
    parser.add_argument("--window", type=str, default=os.getenv("WINDOW_TITLE", "Umamusume"), help="Game window title substring.")
    parser.add_argument("--test-image", type=str, default=None, help="Run a single offline decision test on an image file.")
    parser.add_argument("--no-log", action="store_true", help="Disable saving screenshots & Markdown logs to logs/.")
    args = parser.parse_args()

    def notify_switch(old_m: str, new_m: str, reason: str) -> None:
        console.print(f"[yellow][Model Switch][/yellow] '{old_m}' unavailable ({reason}) -> switched active model to [bold green]{new_m}[/bold green]")

    brain = UmaBrain(on_model_switch=notify_switch)
    controller = GameController(dry_run=not args.auto)
    mode_name = "TEST_IMAGE" if args.test_image else ("AUTOPILOT" if args.auto else "ADVISOR")
    session_logger = SessionLogger(enabled=not args.no_log, mode_label=mode_name)

    if session_logger.session_dir is not None:
        console.print(f"[dim]Saving presentation logs & annotated screenshots to: {session_logger.session_dir}[/dim]")

    # Offline single-image test mode
    if args.test_image:
        img = Image.open(Path(args.test_image)).convert("RGB")
        fake_rect = WindowRect("OfflineImage", 0, 0, img.width, img.height)
        decision = brain.decide(img)
        action_log = controller.perform_action(
            decision.action,
            fake_rect,
            choice_index=decision.choice_index,
            total_choices=decision.total_choices,
            screenshot=img,
        )
        rel_target = controller.get_action_rel_coords(
            decision.action,
            decision.choice_index,
            decision.total_choices,
            screenshot=img,
        )
        saved_img = session_logger.log_single(img, decision, action_log, rel_target=rel_target)
        render_decision(decision, action_log, auto_mode=False, saved_img=saved_img)
        return

    rect = find_game_window(args.window)
    if rect is None:
        console.print(f"[red]Game window containing '{args.window}' not found.[/red]")
        console.print("Visible windows:", list_visible_windows())
        return

    console.print(f"[green]Connected to window:[/green] {rect.title} ({rect.width}x{rect.height})")
    if args.auto:
        console.print("[bold red]AUTOPILOT ENABLED.[/bold red] Press [bold]ESC[/bold] anytime to stop (or move mouse to top-left corner).")
    else:
        console.print("[bold cyan]ADVISOR MODE.[/bold cyan] Press [bold]SPACE[/bold] to analyze current screen, or [bold]ESC[/bold] to quit.")

    backed_out_of_lessons = False
    backed_out_of_training_low_energy = False
    last_lesson_card: str | None = None
    prev_was_lessons_card_click = False
    cancelled_lesson_cards: set[str] = set()
    pal_outings_used = 0
    spent_end_lessons = False

    while True:
        if keyboard.is_pressed("esc"):
            console.print("[yellow]Stopped by user (ESC).[/yellow]")
            break

        if not args.auto:
            if not keyboard.is_pressed("space"):
                time.sleep(0.05)
                continue
            time.sleep(0.25)

        current_rect = find_game_window(args.window) or rect
        screenshot = capture_window(current_rect)

        extra_parts = []
        if backed_out_of_lessons:
            extra_parts.append("NOTE: You ALREADY checked `Lessons` and backed out this turn—do NOT choose `lessons`, `lessons_summer`, or `concert_hub_lessons` again until next turn!")
        if cancelled_lesson_cards:
            extra_parts.append(f"NOTE: These Lesson cards already failed with insufficient points: {sorted(cancelled_lesson_cards)} — do NOT pick them again; pick another `Learnable!` card or `back`!")
        extra_ctx = "\n".join(extra_parts)

        try:
            # 1. Exact End-of-Career Hub handler: drain leftover Performance Points in `end_lessons` FIRST, then pause!
            if args.auto and is_complete_career_hub(screenshot):
                if not spent_end_lessons:
                    spent_end_lessons = True
                    action_log = controller.perform_action("end_lessons", current_rect)
                    console.print("[bold magenta]Reached Complete Career Hub -> opening `Lessons` first to spend all remaining Performance Points![/bold magenta]")
                    time.sleep(args.interval)
                    continue
                console.print("[bold green]Reached Complete Career Hub (all learnable Lessons checked)! Pausing Autopilot so you can spend final Skill Points.[/bold green]")
                break

            # 2. Fast-path in --auto: if already on `training_select`, jump straight to 5-tab batch scan!
            if args.auto and is_training_select_screen(screenshot):
                decision, action_log, previews = scan_training_batch(brain, controller, current_rect, screenshot)
                backed_out_of_training_low_energy = (decision.action == "back")
                saved_img = session_logger.log_training_batch(previews, decision, action_log)
                backed_out_of_lessons = False
                render_decision(decision, action_log, args.auto, saved_img=saved_img)
                time.sleep(args.interval)
                continue

            decision = brain.decide(screenshot, extra_context=extra_ctx)
            st = decision.observed_state.screen_type
            e_pct = decision.observed_state.energy_percent

            # 2b. If we just backed out of training due to low energy (or Energy < 38% on Career Home),
            # use `recreation` ONLY if the pink Light Hello Friend badge is present on `Recreation`; otherwise `rest`!
            pal_badge_ready = has_pal_recreation_badge(screenshot)
            if st == "training_home" and decision.action == "recreation" and not pal_badge_ready:
                # Prevent wasting a low-energy turn on plain Trainee recreation before Light Hello unlocks (unless Mood is Bad/Awful)
                if e_pct is not None and e_pct < 45 and decision.observed_state.mood.lower() not in ("bad", "awful"):
                    decision.action = "rest"
                    decision.reasoning = f"[Light Hello not unlocked/available yet -> using `rest` instead of plain recreation at {e_pct}% Energy] " + decision.reasoning

            if st == "training_home" and (backed_out_of_training_low_energy or (e_pct is not None and e_pct < 38 and decision.action == "open_training")):
                if pal_badge_ready and pal_outings_used < 5 and (e_pct is None or e_pct >= 18):
                    decision.action = "recreation"
                    decision.reasoning = f"[Low-Energy Recovery: Light Hello badge active -> choosing `recreation` at {e_pct}% Energy] " + decision.reasoning
                else:
                    decision.action = "rest"
                    decision.reasoning = f"[Low-Energy Recovery: Light Hello not available -> choosing `rest` at {e_pct}% Energy] " + decision.reasoning
                backed_out_of_training_low_energy = False

            # 3. Proactive Lessons rule: if pink `!` badge is active on Lessons & not yet visited this turn, open Lessons FIRST!
            badge_act = detect_lessons_badge_action(screenshot)
            if not backed_out_of_lessons and badge_act and st in ("training_home", "goal_or_concert_hub"):
                if decision.action not in ("infirmary", badge_act):
                    decision.action = badge_act
                    decision.reasoning = f"[Auto-Lessons: pink `!` badge detected on `{badge_act}` -> spending Performance Points before turn] " + decision.reasoning

            # 4. Guardrail: if clicking a Lesson card stayed on `lessons_select` (dimmed/unaffordable card!), mark it cancelled immediately!
            if st == "lessons_select" and prev_was_lessons_card_click and last_lesson_card:
                cancelled_lesson_cards.add(last_lesson_card)
                prev_was_lessons_card_click = False

            if st == "lessons_select" and decision.action in cancelled_lesson_cards:
                # Pick another remaining card if Gemini gets stuck on a dimmed/cancelled one, or back out
                decision.action = "back"
                decision.reasoning += " [Guardrail: card already unaffordable/cancelled -> `back`]"

            if backed_out_of_lessons and decision.action in ("lessons", "lessons_summer", "goal_race_lessons", "concert_hub_lessons"):
                if st == "goal_or_concert_hub":
                    decision.action = "goal_race_day" if decision.action == "goal_race_lessons" else "concert_hub_start"
                else:
                    decision.action = "open_training"
                decision.reasoning += " [Guardrail: already visited Lessons this turn -> advancing turn]"

            if args.auto and st == "training_select":
                decision, action_log, previews = scan_training_batch(brain, controller, current_rect, screenshot)
                saved_img = session_logger.log_training_batch(previews, decision, action_log)
                backed_out_of_lessons = False
                prev_was_lessons_card_click = False
                cancelled_lesson_cards.clear()
            else:
                action_log = controller.perform_action(
                    decision.action,
                    current_rect,
                    choice_index=decision.choice_index,
                    total_choices=decision.total_choices,
                    screenshot=screenshot,
                )
                # Fast Full-Screen Grand Concert MV Skip Combo (`≡` burger -> `Skip` -> `OK` before HUD auto-hides!)
                if args.auto and decision.action == "fullscreen_menu":
                    time.sleep(0.40)
                    s2 = capture_window(current_rect)
                    if detect_fullscreen_mv_action(s2) == "fullscreen_skip":
                        controller.perform_action("fullscreen_skip", current_rect)
                        time.sleep(0.45)
                        s3 = capture_window(current_rect)
                        if detect_fullscreen_mv_action(s3) == "fullscreen_confirm_ok":
                            controller.perform_action("fullscreen_confirm_ok", current_rect)
                            action_log += " -> fullscreen_skip -> fullscreen_confirm_ok"

                rel_target = controller.get_action_rel_coords(
                    decision.action,
                    decision.choice_index,
                    decision.total_choices,
                    screenshot=screenshot,
                )
                saved_img = session_logger.log_single(screenshot, decision, action_log, rel_target=rel_target)
                if decision.action == "recreation_pal":
                    pal_outings_used += 1
                if st == "lessons_select" and decision.action in ("lesson_card_1", "lesson_card_2", "lesson_card_3"):
                    last_lesson_card = decision.action
                    prev_was_lessons_card_click = True
                else:
                    prev_was_lessons_card_click = False

                if decision.action == "lesson_confirm_cancel" and last_lesson_card:
                    cancelled_lesson_cards.add(last_lesson_card)
                elif decision.action == "lesson_confirm_learn":
                    cancelled_lesson_cards.clear()

                if st == "lessons_select" and decision.action == "back":
                    backed_out_of_lessons = True
                    cancelled_lesson_cards.clear()
                elif decision.action in ("rest", "recreation", "recreation_pal", "recreation_trainee", "infirmary", "goal_race_day", "race_view_results", "concert_hub_start"):
                    backed_out_of_lessons = False
                    cancelled_lesson_cards.clear()

            render_decision(decision, action_log, args.auto, saved_img=saved_img)

        except Exception as exc:
            console.print(f"[red]Error during turn:[/red] {exc}")

        if args.auto:
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
