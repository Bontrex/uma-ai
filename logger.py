"""Automatic screenshot & decision logger for class presentations and documentation.

Creates `logs/session_YYYYMMDD_HHMMSS/` containing:
  - Annotated screenshots (`step_001_event_choice_pick_event_choice.jpg`) showing a bullseye where the AI clicked
  - Side-by-side 5-panel training collages (`step_002_training_batch_5panel.jpg`) with the chosen facility highlighted
  - `decisions.jsonl` (structured machine-readable log)
  - `session_report.md` (ready-to-present Markdown report with embedded images & Gemini reasoning)
"""
from datetime import datetime
import json
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image, ImageDraw

LOGS_ROOT = Path(__file__).parent / "logs"


class SessionLogger:
    def __init__(self, enabled: bool = True, mode_label: str = "ADVISOR"):
        self.enabled = enabled
        self.step = 0
        if not self.enabled:
            self.session_dir = None
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.session_dir = LOGS_ROOT / f"session_{stamp}"
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.session_dir / "decisions.jsonl"
        self.report_path = self.session_dir / "session_report.md"

        header = (
            f"# Uma Musume Gemini AI — Run Documentation\n\n"
            f"- **Started:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"- **Mode:** `{mode_label}`\n\n"
            f"---\n\n"
        )
        self.report_path.write_text(header, encoding="utf-8")

    def log_single(
        self,
        screenshot: Image.Image,
        decision,
        action_log: str,
        rel_target: Optional[Tuple[float, float]] = None,
    ) -> Optional[Path]:
        if not self.enabled or self.session_dir is None:
            return None

        self.step += 1
        st = decision.observed_state.screen_type
        img_name = f"step_{self.step:03d}_{st}_{decision.action}.jpg"
        img_path = self.session_dir / img_name

        annotated = screenshot.copy()
        if rel_target is not None:
            draw = ImageDraw.Draw(annotated)
            cx = int(rel_target[0] * annotated.width)
            cy = int(rel_target[1] * annotated.height)
            # Draw crisp outer green/red bullseye target marker
            for r, color in ((26, (255, 50, 50)), (22, (255, 255, 255)), (8, (50, 255, 90))):
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=4)
            draw.line((cx - 34, cy, cx + 34, cy), fill=(255, 50, 50), width=3)
            draw.line((cx, cy - 34, cx, cy + 34), fill=(255, 50, 50), width=3)

        annotated.thumbnail((1280, 720))
        annotated.save(img_path, format="JPEG", quality=85)

        self._append_records(img_name, decision, action_log)
        return img_path

    def log_training_batch(
        self,
        previews: Dict[str, Image.Image],
        decision,
        action_log: str,
    ) -> Optional[Path]:
        """Stitch all 5 training previews into a single 5-panel comparison image."""
        if not self.enabled or self.session_dir is None:
            return None

        self.step += 1
        img_name = f"step_{self.step:03d}_training_batch_{decision.action}.jpg"
        img_path = self.session_dir / img_name

        order = ["speed", "stamina", "power", "guts", "wit"]
        chosen_key = decision.action.replace("train_", "")
        panels = []
        target_h = 540

        for key in order:
            raw = previews.get(key)
            if raw is None:
                continue
            # Crop to left game viewport (x=0.075..0.505) so all 5 fit cleanly side-by-side
            if raw.width > raw.height:
                w, h = raw.size
                crop = raw.crop((int(w * 0.075), 0, int(w * 0.505), h))
            else:
                crop = raw.copy()
            aspect = crop.width / crop.height
            panel = crop.resize((int(target_h * aspect), target_h), Image.Resampling.LANCZOS)

            draw = ImageDraw.Draw(panel)
            border_color = (40, 255, 90) if key == chosen_key else (90, 90, 90)
            border_w = 8 if key == chosen_key else 2
            draw.rectangle((0, 0, panel.width - 1, panel.height - 1), outline=border_color, width=border_w)
            panels.append(panel)

        if panels:
            total_w = sum(p.width for p in panels)
            collage = Image.new("RGB", (total_w, target_h), (20, 20, 20))
            x_off = 0
            for p in panels:
                collage.paste(p, (x_off, 0))
                x_off += p.width
            collage.save(img_path, format="JPEG", quality=85)

        self._append_records(img_name, decision, action_log)
        return img_path

    def _append_records(self, img_name: str, decision, action_log: str) -> None:
        record = {
            "step": self.step,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "image": img_name,
            "decision": decision.model_dump(),
            "execution": action_log,
        }
        with self.jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        st = decision.observed_state
        action_disp = decision.action
        if decision.action == "pick_event_choice":
            action_disp += f" (Choice {decision.choice_index} of {decision.total_choices})"

        md_entry = (
            f"## Step {self.step}: `{st.screen_type}` → `{action_disp}`\n\n"
            f"- **Turn / Goal:** {st.turn_info}\n"
            f"- **Energy:** {st.energy_percent if st.energy_percent is not None else 'n/a'}% | "
            f"**Mood:** {st.mood} | **Stats:** {st.stats_summary}\n"
            f"- **Confidence:** {decision.confidence:.2f}\n"
            f"- **Execution:** `{action_log}`\n"
            f"- **Gemini Reasoning:** {decision.reasoning}\n\n"
            f"![Step {self.step}]({img_name})\n\n"
            f"---\n\n"
        )
        with self.report_path.open("a", encoding="utf-8") as f:
            f.write(md_entry)
