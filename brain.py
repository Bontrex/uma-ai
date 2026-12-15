import asyncio
import base64
import io
import json
import os
import re
import time
from collections import deque
from typing import Callable, Deque, Dict, List, Optional, Union

import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from capture import (
    detect_centered_green_next_y,
    detect_fullscreen_mv_action,
    detect_lessons_badge_action,
    has_concert_hub_lessons_badge,
    has_pal_recreation_badge,
    is_complete_career_hub,
    is_concert_hub_screen,
    is_goal_race_day_screen,
    is_inspiration_go_screen,
    is_training_select_screen,
    measure_energy_percent,
)
from controller import COORDS_FILE
from prompts import SYSTEM_PROMPT

load_dotenv()

JSON_FALLBACK_INSTRUCTION = """
Return ONLY a single valid JSON object (no markdown commentary outside JSON) matching this exact structure:
{
  "observed_state": {
    "screen_type": "training_home",
    "turn_info": "...",
    "energy_percent": 50,
    "mood": "Great",
    "stats_summary": "..."
  },
  "reasoning": "1-2 concise sentences.",
  "action": "open_training",
  "choice_index": null,
  "total_choices": null,
  "confidence": 0.95
}
""".strip()

LIVE_SPEECH_INSTRUCTION = """
Do NOT speak conversational filler. Speak ONLY these exact labeled fields separated by semicolons in one short line:
screen_type is <screen_type>; action is <action>; choice_index is <1 to 5 or none>; total_choices is <2 to 5 or none>; mood is <mood>; reasoning is <1 short sentence>.
""".strip()


class ObservedState(BaseModel):
    screen_type: str = Field(description="Current UI screen category from the allowed list in system prompt.")
    turn_info: str = Field(default="unknown", description="Turn/date & concert countdown if visible.")
    energy_percent: Optional[int] = Field(default=None, description="Energy bar percentage 0-100 if visible.")
    mood: str = Field(default="unknown", description="Current mood (Great, Good, Normal, Bad, Awful) if visible.")
    stats_summary: str = Field(default="unknown", description="Visible stats summary.")


class AgentDecision(BaseModel):
    observed_state: ObservedState
    reasoning: str = Field(description="Concise 1-2 sentence explanation referencing visible UI details.")
    action: str = Field(description="Exact action name from the allowed list in system prompt.")
    choice_index: Optional[int] = Field(default=None, description="1-based index from top (1..5) ONLY when action == 'pick_event_choice'.")
    total_choices: Optional[int] = Field(default=None, description="Total choice buttons visible on left (2..5) ONLY when action == 'pick_event_choice'.")
    confidence: float = Field(default=0.9, ge=0.0, le=1.0, description="Confidence from 0.0 to 1.0.")
    model_used: Optional[str] = Field(default=None, description="Populated locally with the model/provider that answered.")


def _extract_json_object(raw_text: str) -> str:
    """Extract the first balanced {...} JSON object from raw/markdown model output."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE | re.MULTILINE)
    start = cleaned.find("{")
    if start == -1:
        raise ValueError(f"No JSON object found in response: {raw_text[:120]}")
    depth = 0
    in_str = False
    esc = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return cleaned[start : idx + 1]
    raise ValueError(f"Unclosed JSON object in response: {raw_text[:120]}")


def _parse_live_transcript(transcript: str) -> AgentDecision:
    """Parse spoken keyword transcript from Unlimited Gemini Live API into AgentDecision."""
    norm = transcript.strip()
    low = norm.lower().replace("-", "_")

    def grab_token(key: str, default: str) -> str:
        m = re.search(rf"{key}\s*(?:is|:|=)\s*([a-z0-9_ ]+?)(?:;|,|\.|\||$)", low)
        if not m:
            return default
        return m.group(1).strip().replace(" ", "_")

    screen_type = grab_token("screen_type", "connecting_or_unknown")
    action = grab_token("action", "wait")
    mood = grab_token("mood", "unknown").capitalize()
    c_str = grab_token("choice_index", "none")
    t_str = grab_token("total_choices", "none")
    choice_idx = int(c_str) if c_str.isdigit() else None
    total_ch = int(t_str) if t_str.isdigit() else None

    r_match = re.search(r"reasoning\s*(?:is|:|=)\s*(.+)$", norm, flags=re.IGNORECASE)
    reason = r_match.group(1).strip() if r_match else norm[:160]

    return AgentDecision(
        observed_state=ObservedState(screen_type=screen_type, mood=mood),
        reasoning=reason,
        action=action,
        choice_index=choice_idx,
        total_choices=total_ch,
        confidence=0.85,
    )


class UmaBrain:
    """4-Tier $0 Multi-Provider Decision Engine:
      1. Gemini Flash-Lite / Flash REST (fastest structured JSON)
      2. OpenRouter `:free` Vision models (Nemotron-VL / Gemma-4 free pool)
      3. Google AI Studio Gemma 4 31B (`14,400 RPD` free pool)
      4. Google AI Studio Gemini Live WebSocket (`Unlimited RPD` emergency safety net)
    """

    GEMINI_REST_MODELS = [
        "gemini:gemini-3.5-flash-lite",
        "gemini:gemini-3.1-flash-lite",
        "gemini:gemini-3.5-flash",
        "gemini:gemini-3-flash-preview",
        "gemini:gemini-3.6-flash",
        "gemini:gemini-3.7-flash",
        "gemini:gemini-3.8-flash",
    ]
    OPENROUTER_FREE_MODELS = [
        "openrouter:nvidia/nemotron-3.5-super-vl:free",
        "openrouter:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "openrouter:google/gemma-4-31b-it:free",
        "openrouter:google/gemma-4-26b-a4b-it:free",
    ]
    GEMMA_REST_MODELS = [
        "gemma:gemma-4-31b-it",
    ]
    GEMINI_LIVE_MODELS = [
        "live:gemini-3.8-live",
        "live:gemini-4-live",
    ]
    COOLDOWN_SECONDS = 120.0

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        on_model_switch: Optional[Callable[[str, str, str], None]] = None,
    ):
        self.gemini_key = api_key or os.getenv("GEMINI_API_KEY")
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY")
        if not self.gemini_key and not self.openrouter_key:
            raise ValueError("Set GEMINI_API_KEY or OPENROUTER_API_KEY in .env.")

        self.client = (
            genai.Client(
                api_key=self.gemini_key,
                http_options=types.HttpOptions(
                    timeout=18000,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            if self.gemini_key
            else None
        )
        self.live_client = (
            genai.Client(
                api_key=self.gemini_key,
                http_options=types.HttpOptions(api_version="v1alpha"),
            )
            if self.gemini_key
            else None
        )

        raw_primary = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        primary = raw_primary if ":" in raw_primary else f"gemini:{raw_primary}"

        pool: List[str] = []
        if self.gemini_key:
            pool.extend(self.GEMINI_REST_MODELS)
            pool.extend(self.GEMMA_REST_MODELS)
            pool.extend(self.GEMINI_LIVE_MODELS)
        if self.openrouter_key:
            pool.extend(self.OPENROUTER_FREE_MODELS)

        self.models = [primary] + [m for m in pool if m != primary]
        self.active_model = self.models[0]
        self.cooldown_until: Dict[str, float] = {}
        self.on_model_switch = on_model_switch
        self.history: Deque[str] = deque(maxlen=6)

    @staticmethod
    def _encode_jpeg_bytes(
        screenshot: Image.Image,
        max_dim: int = 1024,
        quality: int = 82,
        crop_left_viewport_only: bool = False,
        magnify_support_stack: bool = False,
    ) -> bytes:
        img = screenshot
        if crop_left_viewport_only and img.width > img.height:
            w, h = img.size
            img = img.crop((int(w * 0.075), 0, int(w * 0.505), h))
        else:
            img = img.copy()

        if magnify_support_stack:
            sw, sh = img.size
            stack = img.crop((int(sw * 0.82), int(sh * 0.13), int(sw * 0.995), int(sh * 0.60)))
            zoom = stack.resize((int(stack.width * 2.1), int(stack.height * 1.85)), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(zoom)
            draw.rectangle((0, 0, zoom.width - 1, zoom.height - 1), outline=(255, 230, 0), width=3)
            img.paste(zoom, (int(sw * 0.42), int(sh * 0.14)))

        img.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()

    @staticmethod
    def _get_energy_bar_bounds() -> tuple:
        left, right = (0.232, 0.126), (0.354, 0.126)
        if COORDS_FILE.exists():
            try:
                data = json.loads(COORDS_FILE.read_text(encoding="utf-8"))
                if "energy_bar_left" in data:
                    left = tuple(data["energy_bar_left"])
                if "energy_bar_right" in data:
                    right = tuple(data["energy_bar_right"])
            except Exception:
                pass
        return left, right

    @staticmethod
    def _normalize_decision(decision: AgentDecision, screenshot: Optional[Image.Image] = None) -> AgentDecision:
        """Enforce deterministic valid actions and pixel-verified screen overrides."""
        if screenshot is not None:
            # 1. Full-screen Grand Concert MV skip sequence (`≡` burger -> `Skip` -> `OK`)
            mv_act = detect_fullscreen_mv_action(screenshot)
            if mv_act is not None:
                decision.observed_state.screen_type = "concert_live"
                decision.action = mv_act
                return decision

            # 2. April Inspiration glowing yellow `GO!` button
            if is_inspiration_go_screen(screenshot):
                decision.observed_state.screen_type = "dialog_or_cutscene"
                decision.action = "inspiration_go"
                return decision

            # 3. Backstage Concert Hub (`Lessons` + `Concert` Goal ribbon)
            if is_concert_hub_screen(screenshot):
                decision.observed_state.screen_type = "goal_or_concert_hub"
                decision.action = "concert_hub_lessons" if has_concert_hub_lessons_badge(screenshot) else "concert_hub_start"
                return decision

            # 4. Mandatory Goal / URA Finale `Race!` Day (`Skills` + `Race!` + `Lessons`)
            if is_goal_race_day_screen(screenshot):
                decision.observed_state.screen_type = "goal_or_concert_hub"
                badge = detect_lessons_badge_action(screenshot)
                decision.action = badge if badge == "goal_race_lessons" else "goal_race_day"
                return decision

            # 5. Real vs. False `Complete Career` Hub
            real_end = is_complete_career_hub(screenshot)
            if real_end:
                decision.observed_state.screen_type = "complete_career_hub"
                decision.action = "wait"
                return decision
            if decision.observed_state.screen_type == "complete_career_hub" and not real_end:
                decision.observed_state.screen_type = "dialog_or_cutscene"
                decision.action = "tap_dialogue"
                decision.reasoning += " [Guardrail: not yet at Complete Career button -> advancing]"

            # 6. Centered lime-green `Next` button (`GREAT SUCCESS`, Concert Schedule, `GOAL COMPLETE!`)
            if not is_training_select_screen(screenshot) and detect_centered_green_next_y(screenshot) is not None:
                decision.observed_state.screen_type = "goal_cleared"
                decision.action = "goal_next"
                return decision

        st = decision.observed_state.screen_type
        # Never allow normal-turn `race` (0.395, 0.888 = right-side Lessons on Goal Day!) on `goal_or_concert_hub`
        if st == "goal_or_concert_hub" and decision.action not in (
            "goal_race_day",
            "goal_race_lessons",
            "concert_hub_start",
            "concert_hub_lessons",
        ):
            decision.action = "goal_race_day"

        forced = {
            "race_paddock": "race_view_results",
            "race_result": "race_result_next",
            "goal_cleared": "goal_next",
            "complete_career_hub": "wait",
            "connecting_or_unknown": "wait",
        }
        if st in forced:
            decision.action = forced[st]
        return decision

    def _candidate_order(self) -> List[str]:
        now = time.time()
        ready = [m for m in self.models if self.cooldown_until.get(m, 0.0) <= now]
        cooling = [m for m in self.models if self.cooldown_until.get(m, 0.0) > now]
        if self.active_model in ready:
            ready.remove(self.active_model)
            ready.insert(0, self.active_model)
        return ready + cooling

    def _invoke_single_backend(self, spec: str, items: List[Union[str, bytes]]) -> AgentDecision:
        provider, model_id = spec.split(":", 1)

        if provider == "gemini":
            assert self.client is not None
            g_contents = [
                types.Part.from_bytes(data=it, mime_type="image/jpeg") if isinstance(it, bytes) else it
                for it in items
            ]
            resp = self.client.models.generate_content(
                model=model_id,
                contents=g_contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=AgentDecision,
                    temperature=0.15,
                ),
            )
            return AgentDecision.model_validate_json(resp.text)

        if provider == "gemma":
            assert self.client is not None
            g_contents = [f"{SYSTEM_PROMPT}\n\n{JSON_FALLBACK_INSTRUCTION}"]
            for it in items:
                g_contents.append(types.Part.from_bytes(data=it, mime_type="image/jpeg") if isinstance(it, bytes) else it)
            resp = self.client.models.generate_content(
                model=model_id,
                contents=g_contents,
                config=types.GenerateContentConfig(temperature=0.15),
            )
            return AgentDecision.model_validate_json(_extract_json_object(resp.text))

        if provider == "openrouter":
            if not self.openrouter_key:
                raise RuntimeError("401 OPENROUTER_API_KEY missing")
            or_content = [{"type": "text", "text": f"{SYSTEM_PROMPT}\n\n{JSON_FALLBACK_INSTRUCTION}"}]
            for it in items:
                if isinstance(it, bytes):
                    b64 = base64.b64encode(it).decode("ascii")
                    or_content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
                else:
                    or_content.append({"type": "text", "text": it})

            resp = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.openrouter_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [{"role": "user", "content": or_content}],
                    "temperature": 0.15,
                    "max_tokens": 4096,
                },
                timeout=25,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"{resp.status_code} OpenRouter error: {resp.text[:120]}")
            msg = resp.json()["choices"][0]["message"]
            text = msg.get("content") or msg.get("reasoning") or ""
            return AgentDecision.model_validate_json(_extract_json_object(text))

        if provider == "live":
            assert self.live_client is not None

            async def _run_live() -> str:
                cfg = types.LiveConnectConfig(
                    response_modalities=["AUDIO"],
                    output_audio_transcription=types.AudioTranscriptionConfig(),
                    system_instruction=types.Content(
                        parts=[types.Part.from_text(text=f"{SYSTEM_PROMPT}\n\n{LIVE_SPEECH_INSTRUCTION}")]
                    ),
                )
                parts = [
                    types.Part.from_bytes(data=it, mime_type="image/jpeg")
                    if isinstance(it, bytes)
                    else types.Part.from_text(text=it)
                    for it in items
                ]
                parts.append(types.Part.from_text(text=LIVE_SPEECH_INSTRUCTION))
                async with self.live_client.aio.live.connect(model=model_id, config=cfg) as session:
                    await session.send_client_content(
                        turns=types.Content(role="user", parts=parts),
                        turn_complete=True,
                    )
                    tx: List[str] = []
                    async for msg in session.receive():
                        sc = msg.server_content
                        if sc and sc.output_transcription and sc.output_transcription.text:
                            tx.append(sc.output_transcription.text)
                        if sc and sc.turn_complete:
                            break
                    return "".join(tx)

            transcript = asyncio.run(asyncio.wait_for(_run_live(), timeout=18.0))
            return _parse_live_transcript(transcript)

        raise ValueError(f"Unknown backend provider '{provider}'")

    def _call_with_fallback(
        self,
        items: List[Union[str, bytes]],
        primary_screenshot: Optional[Image.Image] = None,
    ) -> AgentDecision:
        last_err: Optional[Exception] = None
        candidates = self._candidate_order()
        failed_model: Optional[str] = None
        failed_reason: str = ""

        for spec in candidates:
            try:
                decision = self._invoke_single_backend(spec, items)
                if failed_model and spec != failed_model and self.on_model_switch:
                    self.on_model_switch(failed_model, spec, failed_reason)
                self.active_model = spec

                decision = self._normalize_decision(decision, screenshot=primary_screenshot)
                decision.model_used = spec
                extra = ""
                if decision.action == "pick_event_choice":
                    extra = f" [{decision.choice_index}/{decision.total_choices}]"
                self.history.append(
                    f"- [{decision.observed_state.screen_type}] -> {decision.action}{extra} ({decision.reasoning})"
                )
                return decision
            except Exception as exc:
                last_err = exc
                err_str = str(exc)
                # Put any rate-limited, overloaded, timed-out, or unparseable model on 120s cooldown and continue!
                self.cooldown_until[spec] = time.time() + self.COOLDOWN_SECONDS
                if failed_model is None:
                    failed_model = spec
                    failed_reason = err_str.split("{")[0].strip()[:60]
                continue

        raise RuntimeError(f"All Gemini & OpenRouter free models failed. Last error: {last_err}")

    def decide(self, screenshot: Image.Image, extra_context: str = "") -> AgentDecision:
        bar_left, bar_right = self._get_energy_bar_bounds()
        measured_energy = measure_energy_percent(screenshot, bar_left, bar_right)
        energy_hint = (
            f"Exact pixel-measured Energy bar: {measured_energy}%."
            if measured_energy is not None
            else "Energy bar not detected/occluded on this screen."
        )
        screen_hint = (
            "Exact pixel-detected screen: `training_select` (the 5 circular training buttons + Back button are active; "
            "ONLY `train_speed`, `train_stamina`, `train_power`, `train_guts`, `train_wit`, or `back` are valid!)."
            if is_training_select_screen(screenshot)
            else ""
        )
        lessons_badge_act = detect_lessons_badge_action(screenshot)
        badge_hint = (
            f"Exact pixel-detected notification: `Lessons` button has an active pink `!` badge (`{lessons_badge_act}`) — affordable Songs/Techniques are ready!"
            if lessons_badge_act
            else ""
        )
        pal_avail = has_pal_recreation_badge(screenshot)
        pal_hint = (
            "Exact pixel-detected Friend Outing: `Light Hello` IS unlocked & available on `Recreation`!"
            if pal_avail
            else "Friend Outing (`Light Hello`) badge NOT detected on `Recreation` (use `rest` instead of `recreation` if recovering low Energy unless Mood is Bad/Awful)."
        )
        history_block = "\n".join(self.history) if self.history else "None yet."
        user_prompt = (
            f"Recent actions taken:\n{history_block}\n\n"
            f"{energy_hint}\n"
            f"{screen_hint}\n"
            f"{badge_hint}\n"
            f"{pal_hint}\n"
            f"{extra_context}\n"
            "Analyze the attached screenshot and return the next best action as JSON."
        ).strip()

        jpeg_bytes = self._encode_jpeg_bytes(screenshot, max_dim=1024, quality=82)
        decision = self._call_with_fallback([user_prompt, jpeg_bytes], primary_screenshot=screenshot)
        if measured_energy is not None:
            decision.observed_state.energy_percent = measured_energy
        return decision

    def decide_training_batch(self, previews: Dict[str, Image.Image]) -> AgentDecision:
        """Compare all 5 training previews in ONE API call across any active backend."""
        first_img = next(iter(previews.values()))
        bar_left, bar_right = self._get_energy_bar_bounds()
        measured_energy = measure_energy_percent(first_img, bar_left, bar_right)
        energy_hint = (
            f"Exact pixel-measured Energy bar: {measured_energy}%."
            if measured_energy is not None
            else ""
        )
        history_block = "\n".join(self.history) if self.history else "None yet."
        canonical_order = ["speed", "stamina", "power", "guts", "wit"]
        items: List[Union[str, bytes]] = [
            f"Recent actions taken:\n{history_block}\n\n"
            f"{energy_hint}\n"
            "Below are all 5 training options in exact order: SPEED, STAMINA, POWER, GUTS, WIT.\n"
            "IMPORTANT VISUAL RULE:\n"
            "- ONLY count portraits on the right that have a **colored Stat Logo icon in their top-left corner** "
            "(Shoe/Heart/Dumbbell/Megaphone/Book) + a Friendship bar/`MAX` label as REAL Support Cards!\n"
            "- Ignore/discount plain character circles with NO stat logo and NO friendship bar (those are just backup NPCs = 0 real cards).\n"
            "- **PRIORITY ORDER:**\n"
            "  1. **2+ Rainbows** on the same training -> ALWAYS #1!\n"
            "  2. **Stacked Multi-Partner (`1 ! hint + 2+ real logo cards`, or `3+ real logo cards` total)** -> Beats a lonely solo `1 Rainbow` (when that 1 Rainbow has nothing else with it)!\n"
            "  3. **Solo `1 Rainbow`** (when no other option has a stacked 3+ real logo / `! + 2 real logo` group).\n"
            "  4. **More Unmaxed Real Logo Cards Wins (`2 > 1`):** With 0 Rainbows, **2 real logo cards (even on Wit/Power/Stamina, e.g. 2 Speed logo cards on Wit) ALWAYS beats only 1 real logo card on Speed**!\n"
            "- **LOW ENERGY RULE:** If Energy is <38% (so Speed/Stamina/Power have ~25-45% Failure) and Wit does NOT have a 0%-failure Rainbow or 2+ real logo cards, "
            "choose **`back`** instead of settling for `train_wit` so we can recover Energy via `Light Hello` Recreation / Rest!\n"
            "State the real logo-card count, rainbows, `!` hints, and Failure % for each option in `reasoning`, then pick the best `train_*` action or `back`."
        ]
        for label in canonical_order:
            if label in previews:
                items.append(f"=== {label.upper()} TRAINING ===")
                items.append(
                    self._encode_jpeg_bytes(
                        previews[label],
                        max_dim=800,
                        quality=85,
                        crop_left_viewport_only=True,
                        magnify_support_stack=True,
                    )
                )

        decision = self._call_with_fallback(items)
        if measured_energy is not None:
            decision.observed_state.energy_percent = measured_energy
        return decision
