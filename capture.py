from dataclasses import dataclass
from typing import Optional, Tuple

import mss
import pygetwindow as gw
from PIL import Image


@dataclass
class WindowRect:
    """Bounding box of the target game window in screen coordinates."""
    title: str
    left: int
    top: int
    width: int
    height: int

    def to_screen_coords(self, rel_x: float, rel_y: float) -> Tuple[int, int]:
        """Convert normalized (0.0-1.0) window coordinates to absolute screen pixels."""
        abs_x = int(self.left + rel_x * self.width)
        abs_y = int(self.top + rel_y * self.height)
        return abs_x, abs_y


def find_game_window(title_substring: str = "Umamusume") -> Optional[WindowRect]:
    """Locate the first visible window whose title contains `title_substring`."""
    needle = title_substring.lower()
    for win in gw.getAllWindows():
        if not win.title:
            continue
        if needle in win.title.lower() and win.width > 100 and win.height > 100:
            if win.isMinimized:
                continue
            return WindowRect(
                title=win.title,
                left=int(win.left),
                top=int(win.top),
                width=int(win.width),
                height=int(win.height),
            )
    return None


def list_visible_windows() -> list[str]:
    """Return titles of all non-empty visible windows for debugging."""
    return [w.title for w in gw.getAllWindows() if w.title and w.width > 100 and w.height > 100]


def capture_window(rect: WindowRect) -> Image.Image:
    """Capture a screenshot of the given WindowRect as an RGB PIL Image."""
    monitor = {
        "left": rect.left,
        "top": rect.top,
        "width": rect.width,
        "height": rect.height,
    }
    with mss.mss() as sct:
        raw = sct.grab(monitor)
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def measure_energy_percent(
    img: Image.Image,
    bar_left: Tuple[float, float] = (0.232, 0.126),
    bar_right: Tuple[float, float] = (0.354, 0.126),
) -> Optional[int]:
    """Deterministically measure the Energy bar fill % on the 16:9 PC layout.

    Verifies that every column is either bright rainbow fill OR flat grey empty track
    (~RGB 90-135) so dimmed modals/cutscenes return None instead of false readings.
    """
    w, h = img.size
    y = int(h * ((bar_left[1] + bar_right[1]) / 2.0))
    x_start = int(w * bar_left[0])
    x_end = int(w * bar_right[0])
    if x_end <= x_start or y >= h:
        return None

    filled = 0
    valid_track = 0
    total = x_end - x_start

    for x in range(x_start, x_end):
        r, g, b = img.getpixel((x, y))
        sat = max(r, g, b) - min(r, g, b)
        avg = (r + g + b) // 3
        if sat > 45 and max(r, g, b) > 130:
            filled += 1
            valid_track += 1
        elif sat <= 22 and 75 <= avg <= 145:
            valid_track += 1

    # If <80% of the strip looks like either filled rainbow or clean grey track,
    # the Energy bar is covered by a modal/cutscene or not on this screen.
    if valid_track / total < 0.80:
        return None

    return min(100, max(0, round((filled / total) * 100)))


def detect_selected_training(img: Image.Image) -> str:
    """Detect which of the 5 training icons is currently selected/elevated.

    Measures text-edge contrast inside the 'Failure X%' pill zone (y=0.728..0.743)
    directly above each of the 5 facility columns so we never double-click an
    already-selected training icon during batch scanning.
    """
    cols = [
        ("speed", 0.175),
        ("stamina", 0.231),
        ("power", 0.287),
        ("guts", 0.345),
        ("wit", 0.401),
    ]
    w, h = img.size
    scores = {}
    for name, cx in cols:
        edges = 0
        x0 = max(0, int(w * (cx - 0.024)))
        x1 = min(w, int(w * (cx + 0.024)))
        for yr in (0.728, 0.731, 0.734, 0.737, 0.740, 0.743):
            y = min(h - 1, int(h * yr))
            prev = sum(img.getpixel((x0, y))) // 3
            for x in range(x0 + 1, x1):
                cur = sum(img.getpixel((x, y))) // 3
                if abs(cur - prev) > 65:
                    edges += 1
                prev = cur
        scores[name] = edges
    return max(scores, key=scores.get)


def is_training_select_screen(img: Image.Image) -> bool:
    """Fast <0.1ms pixel check for `training_select` (Energy bar + white Back pill + Stamina red heart)."""
    if measure_energy_percent(img) is None:
        return False
    w, h = img.size
    c1 = img.getpixel((int(w * 0.094), int(h * 0.965)))
    c2 = img.getpixel((int(w * 0.132), int(h * 0.965)))
    if not (min(c1) > 238 and min(c2) > 238):
        return False
    # Check Stamina red heart at unselected (y=0.840) or elevated (y=0.805) position
    for yr in (0.840, 0.805):
        r, g, b = img.getpixel((int(w * 0.231), int(h * yr)))
        if r > 210 and g < 105 and b < 110:
            return True
    return False


def is_complete_career_hub(img: Image.Image) -> bool:
    """Exact <0.1ms pixel verification for the true End-of-Career `Complete Career` Hub.

    Checks the simultaneous presence of:
      1. Teal `Skills` button at (0.160, 0.835)
      2. Coral-pink `Complete Career` button at (0.250, 0.845)
      3. Violet-magenta `Lessons` button at (0.370, 0.835)
      4. Lavender `Remaining Performance Points` banner at (0.288, 0.658)
    """
    w, h = img.size
    sk_r, sk_g, sk_b = img.getpixel((int(w * 0.160), int(h * 0.835)))
    cc_r, cc_g, cc_b = img.getpixel((int(w * 0.250), int(h * 0.845)))
    ls_r, ls_g, ls_b = img.getpixel((int(w * 0.370), int(h * 0.835)))
    rb_r, rb_g, rb_b = img.getpixel((int(w * 0.288), int(h * 0.658)))

    is_skills = sk_r < 105 and sk_g > 165 and sk_b > 185
    is_complete_btn = cc_r > 205 and cc_g < 135 and 105 <= cc_b <= 195
    is_lessons = ls_r > 195 and ls_g < 145 and ls_b > 195
    is_ribbon = 145 <= rb_r <= 215 and 115 <= rb_g <= 185 and rb_b > 220
    return is_skills and is_complete_btn and is_lessons and is_ribbon


def _count_hot_pink_badge(img: Image.Image, x0: float, x1: float, y0: float, y1: float) -> int:
    w, h = img.size
    hits = 0
    for x in range(int(w * x0), int(w * x1), 2):
        for y in range(int(h * y0), int(h * y1), 2):
            r, g, b = img.getpixel((x, y))
            if r > 225 and g < 85 and 80 <= b <= 185:
                hits += 1
    return hits


def detect_lessons_badge_action(img: Image.Image) -> Optional[str]:
    """Detect the hot-pink `!` notification badge on `Lessons` across Career Home, Summer Camp, and Race Day.

    Returns the exact action name (`lessons`, `lessons_summer`, or `goal_race_lessons`) if
    affordable Songs/Techniques are waiting in `Lessons`, else None.
    """
    if is_training_select_screen(img) or is_complete_career_hub(img):
        return None
    if measure_energy_percent(img) is None:
        return None

    if _count_hot_pink_badge(img, 0.340, 0.360, 0.832, 0.868) >= 20:
        return "lessons"
    if _count_hot_pink_badge(img, 0.308, 0.328, 0.832, 0.868) >= 20:
        return "lessons_summer"
    if _count_hot_pink_badge(img, 0.412, 0.432, 0.790, 0.825) >= 20:
        return "goal_race_lessons"
    return None


def is_concert_hub_screen(img: Image.Image) -> bool:
    """Exact <0.1ms pixel check for the `1st/2nd/3rd/4th/Grand Concert` Hub (`Lessons` + `Concert` Goal ribbon).

    Prevents the LLM from mistaking the backstage Concert Hub for a `dialog_or_cutscene`
    when reading `'The First Concert Begins!'` in the right-side `Log` panel!
    """
    w, h = img.size
    # 1. Red `Goal` ribbon above `Concert` button at (0.320, 0.778)
    gr_r, gr_g, gr_b = img.getpixel((int(w * 0.320), int(h * 0.778)))
    # 2. Violet-magenta `Lessons` button on the left at (0.222, 0.858)
    lb_r, lb_g, lb_b = img.getpixel((int(w * 0.222), int(h * 0.858)))

    is_goal_ribbon = gr_r > 205 and gr_g < 85 and gr_b < 85
    is_left_lessons = lb_r > 190 and lb_g < 140 and lb_b > 190
    return is_goal_ribbon and is_left_lessons


def has_concert_hub_lessons_badge(img: Image.Image) -> bool:
    """Check if the pink `!` badge is present on the left `Lessons` button on a Concert Hub screen."""
    if not is_concert_hub_screen(img):
        return False
    return _count_hot_pink_badge(img, 0.238, 0.262, 0.790, 0.830) >= 20


def is_goal_race_day_screen(img: Image.Image) -> bool:
    """Exact <0.1ms pixel check for Mandatory Goal / URA Finale `Race!` Day (`Skills` + `Race!` + `Lessons`).

    Prevents the LLM from calling Goal / URA Finale Race Day `training_home` and clicking
    `open_training` (y=0.775) above the `Race!` button (y=0.848)!
    """
    w, h = img.size
    sk_r, sk_g, sk_b = img.getpixel((int(w * 0.181), int(h * 0.865)))
    rib_r, rib_g, rib_b = img.getpixel((int(w * 0.250), int(h * 0.778)))
    ls_r, ls_g, ls_b = img.getpixel((int(w * 0.365), int(h * 0.865)))

    is_left_skills = sk_r < 140 and sk_g > 185 and sk_b > 195
    is_race_ribbon = rib_r > 215 and rib_g < 90 and rib_b < 90
    is_right_lessons = ls_r > 195 and ls_g < 165 and ls_b > 205
    return is_left_skills and is_race_ribbon and is_right_lessons


def is_inspiration_go_screen(img: Image.Image) -> bool:
    """Exact <0.1ms pixel check for the glowing golden `GO!` button during April Inspiration."""
    w, h = img.size
    # Top-left spotlight background at (0.105, 0.150) is dark navy/black during Inspiration
    bg = img.getpixel((int(w * 0.105), int(h * 0.150)))
    if max(bg) > 90:
        return False
    g1 = img.getpixel((int(w * 0.260), int(h * 0.815)))
    g2 = img.getpixel((int(w * 0.315), int(h * 0.815)))
    return (
        g1[0] > 235 and 170 <= g1[1] <= 235 and g1[2] < 80
        and g2[0] > 235 and 170 <= g2[1] <= 235 and g2[2] < 80
    )


def detect_centered_green_next_y(img: Image.Image) -> Optional[float]:
    """Detect the exact vertical center of a centered lime-green `Next` button (e.g. GREAT SUCCESS,
    Concert Schedule, GOAL COMPLETE!). Excludes `race_list` (which has a white `Back` button at bottom-left).
    """
    w, h = img.size
    # Exclude screens with a white `Back` pill at bottom-left (like `race_list` or `training_select`)
    b1 = img.getpixel((int(w * 0.094), int(h * 0.965)))
    b2 = img.getpixel((int(w * 0.132), int(h * 0.965)))
    if min(b1) > 238 and min(b2) > 238:
        return None

    ys = []
    for yr_int in range(835, 935, 3):
        yr = yr_int / 1000.0
        y = int(h * yr)
        r1, g1, b1 = img.getpixel((int(w * 0.245), y))
        r2, g2, b2 = img.getpixel((int(w * 0.330), y))
        if (g1 > 185 and b1 < 55 and g1 - b1 > 135) and (g2 > 185 and b2 < 55 and g2 - b2 > 135):
            ys.append(yr)
    if len(ys) < 4:
        return None
    return round(sum(ys) / len(ys), 4)


def detect_right_modal_green_ok_y(img: Image.Image) -> Optional[float]:
    """Detect the exact vertical center (y=0.60..0.76) of a right-side green modal confirm button
    (`OK` on Recreation/Rest/Playback at y~0.651 vs `Race`/`Start` at y~0.717).
    """
    w, h = img.size
    ys = []
    for yr_int in range(600, 765, 3):
        yr = yr_int / 1000.0
        y = int(h * yr)
        r1, g1, b1 = img.getpixel((int(w * 0.315), y))
        r2, g2, b2 = img.getpixel((int(w * 0.395), y))
        if (g1 > 185 and b1 < 55 and g1 - b1 > 135) and (g2 > 185 and b2 < 55 and g2 - b2 > 135):
            ys.append(yr)
    if len(ys) < 4:
        return None
    return round(sum(ys) / len(ys), 4)


def detect_fullscreen_mv_action(img: Image.Image) -> Optional[str]:
    """Detect Full-Screen Landscape Concert MV HUD states (`≡` burger, `Skip` drawer, or `OK` confirm)."""
    w, h = img.size
    # 1. Centered full-screen `Would you like to skip the concert?` green `OK` button at (0.569, 0.650)
    ok_l = img.getpixel((int(w * 0.535), int(h * 0.650)))
    ok_r = img.getpixel((int(w * 0.600), int(h * 0.650)))
    if (ok_l[1] > 175 and ok_l[2] < 45 and ok_l[1] - ok_l[2] > 135) and (
        ok_r[1] > 175 and ok_r[2] < 45 and ok_r[1] - ok_r[2] > 135
    ):
        return "fullscreen_confirm_ok"

    # 2. Top-right brown `Photo` camera icon at (0.932, 0.081) + white circular `≡` button at (0.932, 0.925)
    ph_r, ph_g, ph_b = img.getpixel((int(w * 0.932), int(h * 0.081)))
    bg_r, bg_g, bg_b = img.getpixel((int(w * 0.932), int(h * 0.925)))
    is_photo_icon = 100 <= ph_r <= 165 and 50 <= ph_g <= 95 and ph_b <= 50
    is_white_burger = min(bg_r, bg_g, bg_b) > 240
    if is_photo_icon and is_white_burger:
        sk_r, sk_g, sk_b = img.getpixel((int(w * 0.932), int(h * 0.545)))
        if min(sk_r, sk_g, sk_b) > 240:
            return "fullscreen_skip"
        return "fullscreen_menu"

    return None


def has_pal_recreation_badge(img: Image.Image) -> bool:
    """Detect whether Friend/Pal (`Light Hello`) outings are currently unlocked & available on `Recreation`.

    Checks:
      1. Yellow-orange `Recreation` button border at (0.251, 0.922) -> ~(247, 150, 8)
      2. Pink/magenta Friend smiley badge at top-right of `Recreation` (0.266..0.286, 0.835..0.862)
    Returns False early in Junior Year (before Light Hello unlocks), during Summer Camp,
    and after all 5 Light Hello outings are completed—so the bot cleanly falls back to `rest`!
    """
    if is_training_select_screen(img) or is_complete_career_hub(img):
        return False
    if measure_energy_percent(img) is None:
        return False

    w, h = img.size
    yr, yg, yb = img.getpixel((int(w * 0.251), int(h * 0.922)))
    if not (yr > 220 and yg > 135 and yb < 80):
        return False

    hits = 0
    for x in range(int(w * 0.266), int(w * 0.286), 2):
        for y in range(int(h * 0.835), int(h * 0.862), 2):
            r, g, b = img.getpixel((x, y))
            if r > 215 and b > 140 and (b - g) > 25:
                hits += 1
    return hits >= 30
