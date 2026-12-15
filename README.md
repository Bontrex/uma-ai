# Uma Musume Gemini AI (`Our Grand Concert` Autonomous Agent)

An autonomous Hybrid **Pixel-CV + Multimodal LLM** agent that plays **Uma Musume: Pretty Derby** (Global PC — *Our Grand Concert* / Grand Live Career Mode) end-to-end.

## Highlights
- **Hybrid Perception (`capture.py`):** Instant `<1 ms` pixel sensors for exact Energy bar %, `Lessons` / `Light Hello` notification badges, raised training-tab detection, and UI gate verification.
- **5-in-1 Training Batch + 2× ROI Zoom (`brain.py`, `main.py`):** Previews all 5 facilities in `~1.1s`, overlays a `2×` magnified Support-Card stack inset so `8×8px` stat logos stay sharp, and compares all 5 workouts in a single VLM call.
- **Domain Strategy Prompting (`prompts.py`):** Encodes *Our Grand Concert* Song/Technique priorities, Support Card rainbow/logo hierarchy, and in-screen `Choices` panel event reading with Pydantic structured JSON output.
- **14-Model `$0` Auto-Rotation (`brain.py`):** Seamless sticky failover across **Gemini Flash/Flash-Lite**, **Gemma 4 31B**, **Gemini Live WebSockets**, and **OpenRouter `:free` Vision**.
- **Automated Audit & Slide Logger (`logger.py`):** Saves target-bullseye screenshots, stitched 5-panel training collages, `decisions.jsonl`, and `session_report.md`.

## Quick Start

1. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY` (and optional `OPENROUTER_API_KEY`).
3. Run in safe **Advisor (Dry-Run) Mode** (`SPACE` to analyze, `ESC` to quit):
   ```powershell
   python main.py
   ```
4. Run **Full Autopilot Mode** (`ESC` or move mouse to top-left corner anytime to stop):
   ```powershell
   python main.py --auto
   ```

## Documentation
- **[HOW_IT_WORKS.md](HOW_IT_WORKS.md)** — Architecture diagram, Prompt Engineering techniques, and design overview.
- **[PRESENTATION_AND_TIMESTAMPS.md](PRESENTATION_AND_TIMESTAMPS.md)** — File-by-file code walkthrough and full gameplay video timestamp index.
