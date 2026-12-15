import json
import random
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

import pyautogui

from capture import WindowRect, detect_centered_green_next_y, detect_right_modal_green_ok_y

# Built-in safety: moving mouse to top-left corner aborts pyautogui
pyautogui.FAILSAFE = True

COORDS_FILE = Path(__file__).parent / "coords.json"

# Pixel-verified normalized (x, y) coordinates (0.0 to 1.0) for the 1920x1080 Global PC client.
DEFAULT_COORDS: Dict[str, Tuple[float, float]] = {
    # Career Home (Normal & Summer Camp)
    "rest": (0.181, 0.778),             # Also 'Rest & Recreation' in Summer Camp
    "open_training": (0.288, 0.775),
    "skills": (0.394, 0.778),
    "infirmary": (0.184, 0.890),
    "recreation": (0.251, 0.890),
    "lessons": (0.324, 0.890),          # Grand Concert Lessons (normal turn)
    "lessons_summer": (0.288, 0.890),   # Grand Concert Lessons (Summer Camp 3-button row)
    "race": (0.395, 0.888),

    # Mandatory Goal Race Day & Concert Turn Hubs
    "goal_race_day": (0.288, 0.848),    # Center 'Race!' button on GOAL turns
    "goal_race_lessons": (0.396, 0.848),# 'Lessons' button on GOAL Race Day turns
    "concert_hub_lessons": (0.222, 0.840),
    "concert_hub_start": (0.355, 0.840),

    # Training Sub-screen (y=0.832 safely overlaps both unselected & elevated icons)
    "train_speed": (0.175, 0.832),
    "train_stamina": (0.231, 0.832),
    "train_power": (0.287, 0.832),
    "train_guts": (0.345, 0.832),
    "train_wit": (0.401, 0.832),
    "back": (0.114, 0.966),

    # Event Effects Toggle (opens right-side 'Choices' preview if closed)
    "toggle_event_effects": (0.405, 0.778),

    # Recreation Partner Selection Popup (Light Hello / Friend vs Trainee)
    "recreation_pal": (0.287, 0.351),
    "recreation_trainee": (0.287, 0.464),

    # Grand Concert Lessons & Confirmation Modal
    "lesson_card_1": (0.288, 0.280),
    "lesson_card_2": (0.288, 0.492),
    "lesson_card_3": (0.288, 0.705),
    "lesson_confirm_learn": (0.358, 0.925),   # 'Learn' or 'Schedule'
    "lesson_confirm_cancel": (0.218, 0.925),  # 'Cancel' when unaffordable/unwanted

    # Races & Goal Progression
    "race_list_enter": (0.288, 0.848),
    "race_view_results": (0.241, 0.920),      # Skips 3D race directly to results
    "race_result_next": (0.354, 0.924),       # Advances past race rewards (avoids Watch Concert)
    "goal_next": (0.290, 0.893),              # 'Next' on GOAL COMPLETE!

    # Common In-Career Modals & Confirmations
    "modal_confirm_right": (0.358, 0.719),    # 'Race' (Enter race?) / 'Start' (1st Concert?)
    "modal_cancel_left": (0.218, 0.719),
    "modal_close_center": (0.288, 0.719),     # 'Close' on Menu / Active Concert Bonuses
    "details_close_bottom": (0.288, 0.926),   # 'Close' on Umamusume Details
    "rest_confirm_ok": (0.364, 0.644),

    # Cutscenes, Dialogues & Grand Concert Live Skip Flow
    "tap_dialogue": (0.288, 0.220),           # Safe upper-viewport tap (never overlaps Training button at y=0.775!)
    "inspiration_go": (0.288, 0.815),         # Glowing golden 'GO!' circle during April Inspiration
    "concert_playback_ok": (0.357, 0.651),    # 'OK' on Confirm Playback (Landscape)
    "concert_on_stage": (0.285, 0.578),       # Glowing 'ON STAGE!' button
    "concert_mini_skip": (0.472, 0.959),      # Bottom-right skip icon during mini concerts
    "fullscreen_tap_center": (0.500, 0.500),  # Summons HUD in full-screen finale MV
    "fullscreen_menu": (0.946, 0.925),        # Opens right drawer in full-screen MV
    "fullscreen_skip": (0.946, 0.545),        # 'Skip' inside full-screen MV drawer
    "fullscreen_confirm_ok": (0.569, 0.650),  # 'OK' on full-screen skip confirmation

    # End-of-Career Hub
    "end_skills": (0.184, 0.825),
    "complete_career": (0.288, 0.825),
    "end_lessons": (0.393, 0.825),

    # Energy Bar inner bounds
    "energy_bar_left": (0.232, 0.126),
    "energy_bar_right": (0.354, 0.126),
}


def compute_event_choice_coords(choice_index: int, total_choices: int) -> Tuple[float, float]:
    """Compute exact (x, y) for 2, 3, 4, or 5-choice events using bottom-anchored geometry.

    In Uma Musume PC, the bottom choice always sits at y=0.698 and each choice above
    steps up by 0.103:
      2 choices -> 1: 0.595, 2: 0.698
      3 choices -> 1: 0.492, 2: 0.595, 3: 0.698
      4 choices -> 1: 0.389, 2: 0.492, 3: 0.595, 4: 0.698
      5 choices -> 1: 0.286, 2: 0.389, 3: 0.492, 4: 0.595, 5: 0.698
    """
    total = max(2, min(5, total_choices))
    idx = max(1, min(total, choice_index))
    rel_y = round(0.698 - (total - idx) * 0.103, 4)
    return 0.288, rel_y


class GameController:
    """Handles safe, human-like mouse actuation relative to the game window."""

    def __init__(self, dry_run: bool = True, jitter_px: int = 4):
        self.dry_run = dry_run
        self.jitter_px = jitter_px
        self.coords = self._load_coords()

    def _load_coords(self) -> Dict[str, Tuple[float, float]]:
        coords = dict(DEFAULT_COORDS)
        if COORDS_FILE.exists():
            try:
                custom = json.loads(COORDS_FILE.read_text(encoding="utf-8"))
                for key, val in custom.items():
                    if key in coords and isinstance(val, (list, tuple)) and len(val) == 2:
                        coords[key] = (float(val[0]), float(val[1]))
            except Exception:
                pass
        return coords

    def _click_rel(self, label: str, rel_x: float, rel_y: float, rect: WindowRect) -> str:
        x, y = rect.to_screen_coords(rel_x, rel_y)
        jx = x + random.randint(-self.jitter_px, self.jitter_px)
        jy = y + random.randint(-self.jitter_px, self.jitter_px)

        if self.dry_run:
            return f"[DRY RUN] Would click '{label}' at ({jx}, {jy}) [rel=({rel_x:.3f}, {rel_y:.3f})]"

        duration = random.uniform(0.10, 0.22)
        pyautogui.moveTo(jx, jy, duration=duration, tween=pyautogui.easeOutQuad)
        time.sleep(random.uniform(0.04, 0.09))
        pyautogui.click()
        return f"Clicked '{label}' at ({jx}, {jy})"

    def perform_event_choice(self, choice_index: int, total_choices: int, rect: WindowRect) -> str:
        rel_x, rel_y = compute_event_choice_coords(choice_index, total_choices)
        return self._click_rel(f"event_choice_{choice_index}_of_{total_choices}", rel_x, rel_y, rect)

    def get_action_rel_coords(
        self,
        action: str,
        choice_index: Optional[int] = None,
        total_choices: Optional[int] = None,
        screenshot=None,
    ) -> Optional[Tuple[float, float]]:
        """Return normalized (0.0-1.0) target coordinates for visualization/logging."""
        if action in ("wait", "none", "unknown"):
            return None
        if action == "pick_event_choice":
            idx = choice_index or 1
            total = total_choices or max(2, idx)
            return compute_event_choice_coords(idx, total)
        if screenshot is not None:
            if action == "goal_next":
                ny = detect_centered_green_next_y(screenshot)
                if ny is not None:
                    return (0.288, ny)
            elif action in ("modal_confirm_right", "rest_confirm_ok", "concert_playback_ok"):
                my = detect_right_modal_green_ok_y(screenshot)
                if my is not None:
                    return (0.358, my)
        return self.coords.get(action)

    def perform_action(
        self,
        action: str,
        rect: WindowRect,
        choice_index: Optional[int] = None,
        total_choices: Optional[int] = None,
        screenshot=None,
    ) -> str:
        """Execute (or simulate in dry_run) the requested action."""
        if action in ("wait", "none", "unknown"):
            return f"No click ({action})"

        if action == "pick_event_choice":
            idx = choice_index or 1
            total = total_choices or max(2, idx)
            return self.perform_event_choice(idx, total, rect)

        rel = self.get_action_rel_coords(action, choice_index, total_choices, screenshot=screenshot)
        if rel is None:
            return f"Unknown action '{action}' (not mapped)"

        return self._click_rel(action, rel[0], rel[1], rect)
