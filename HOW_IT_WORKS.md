# Uma Musume Gemini AI — System Architecture & Prompt Engineering Guide

## 1. What Problem Is the AI Solving? *(For Non-Players)*

**Uma Musume: Pretty Derby** (*Career Mode — Our Grand Concert*) is **not** a reflex action game—it is a **70+ turn stochastic resource-management and sequential decision-making simulation** (similar to managing an athlete's 3-year training schedule under uncertainty).

On every turn, the agent must balance competing variables that cannot be solved with a static macro or fixed autoclicker:
- **Energy & Non-Linear Failure Risk (0–100%):** Every workout consumes Energy. As Energy drops, the probability of an injury/training failure rises sharply (`0%` → `19%` → `80%+`), causing severe stat penalties and negative status conditions.
- **Mood Multiplier (`Awful` → `Great`):** Directly scales all training gains (`-20%` to `+20%`).
- **5 Competing Attributes (`Speed`, `Stamina`, `Power`, `Guts`, `Wit`):** Must meet hidden distance thresholds for mandatory tournament races (e.g., *Agnes Tachyon* must pass a 3,000m endurance check at *Kikuka Sho* while maximizing *Speed* `1200+` and *Power* `~1000`).
- **Stochastic Support Card Placement:** Each turn, 6 equipped **Deck Support Cards** (plus non-deck distractor NPCs) randomly scatter across the 5 training facilities:
  - Building a card's gauge unlocks **Rainbow (Friendship) Training** (massive multiplicative stat gains).
  - **`!` Skill Hint badges** award discounted race skills.
  - **Visual Distractors:** Non-deck backup characters also appear in the same list *without* stat logos or friendship bars—a naive counter gets baited into low-value turns.
- **Scenario Economy (*Our Grand Concert*):** Training generates 5 colored **Performance Point** currencies (`Da`, `Pa`, `Vo`, `Vi`, `Co`) used to buy **Songs** (permanent training multipliers) and **Techniques** before scheduled Concerts.
- **Branching Narrative Events:** Random 2-to-5 choice events pop up mid-turn with different Energy, Mood, Stat, or Skill rewards.

---

## 2. System Architecture (Hybrid CV + Multimodal LLM Loop)

Pure Computer Vision (template autoclickers) cannot reason about multi-stat trade-offs, while a pure naive Vision-Language Model (VLM) misreads pixel progress bars and takes 75+ seconds if it queries 5 training screens one by one.

Our system uses a **Hybrid Neuro-Symbolic Architecture** combining deterministic pixel measurements (`<1 ms`), multi-image VLM reasoning (`~2–4 s`), and deterministic state guardrails:

```mermaid
flowchart LR
    A["Game Window (1920x1080)\ncapture.py (mss)"] --> B["Deterministic Pixel CV\n• Exact Energy Bar %\n• Active Training Detector"]
    A --> C["Smart JPEG Encoder\nbrain.py (700-1024px)"]
    B --> D["Gemini Multimodal Brain\n(gemini-3.1-flash-lite + Fallbacks)\nprompts.py + Turn Memory"]
    C --> D
    D --> E["Structured JSON Output\n(Pydantic AgentDecision)\n+ State Guardrails"]
    E --> F["Window-Relative Controller\ncontroller.py (Jitter + Failsafe)"]
    E --> G["Presentation Logger\nlogger.py (Annotated JPEGs +\n5-Panel Collage + Report.md)"]
```

---

## 3. Core Prompt Engineering & AI Techniques Used

### A. Grounded Multimodal Prompting *(Eliminating VLM Bar Hallucinations)*
VLMs routinely misestimate continuous progress bars (e.g., reading a `100%` rainbow Energy bar as `80%` because its right tip is orange-red).
- **Solution:** `measure_energy_percent()` in `capture.py` scans RGB saturation along the exact Energy bar coordinates (`x = 0.232..0.354, y = 0.126`), validates the grey background track so modals return `None`, and injects `"Exact pixel-measured Energy bar: 99%."` directly into the Gemini user prompt.

### B. 5-in-1 Comparative Multi-Image Batching *(5× Latency Reduction)*
Inspecting all 5 facilities (`Speed`, `Stamina`, `Power`, `Guts`, `Wit`) one API call at a time would require `5 × ~5s = 25s+` per turn.
- **Solution:** When `training_select` opens, `detect_selected_training()` identifies which facility is already elevated (preventing accidental double-click execution), previews the remaining 4 facilities in `~1.1s`, and sends **all 5 cropped previews in a single Gemini API call** (`decide_training_batch()`).

### C. Explicit Visual Disambiguation + 2× ROI Support Magnification
In `prompts.py` and `brain.py`, we combine visual feature engineering with prompt hierarchy:
1. **2× Region-of-Interest (ROI) Magnification:** `_encode_jpeg_bytes(..., magnify_support_stack=True)` crops the right-side Support Card column (`x = 82%..99%`) and overlays a `2×` magnified inset onto empty mid-screen space before VLM encoding so `8×8px` stat logos stay razor-sharp without extra API calls.
2. **Real Deck Support Cards vs. Blank NPCs:** Only portraits carrying a **colored top-left Stat Logo** + **Friendship bar / `MAX` badge** count as real Support Cards; plain circles without logos are ignored (`2+ Rainbows > Stacked ! + 2+ real logos > Solo 1 Rainbow > More real logos`).

### D. In-Screen Grounded Event Reading *(Zero-External-DB Event Solver)*
On the PC dual-pane layout, the right half of the window (`x = 0.54..0.87`) displays the **`Choices`** outcome panel showing exact stat/energy deltas for every dialogue option.
- **Solution:** Single-screen captures preserve both panes (`1024px` JPEG) so Gemini reads exact outcomes directly off the screen before outputting `pick_event_choice` (`choice_index`, `total_choices`).

### E. 4-Tier `$0` Multi-Provider Failover *(14 Free Models + Sticky Cooldowns)*
A full 2-hour Career run requires ~800–950 decisions, exceeding any single free-tier `15 RPM` / `500 RPD` bucket. `UmaBrain` sets `HttpRetryOptions(attempts=1)` for instant `<0.5s` failover with 120-second cooldowns across **14 free models**:
1. **Tier 1 — Gemini Flash-Lite & Flash REST (7 models):** Structured Pydantic `response_schema`.
2. **Tier 2 — Gemma 4 31B (`14,400 RPD`):** High-quota Google AI Studio pool.
3. **Tier 3 — Gemini 3.8 / 4 Live WebSockets (`Unlimited RPD`):** Real-time `bidiGenerateContent` audio-transcription parsed into `AgentDecision`.
4. **Tier 4 — OpenRouter `:free` Vision (4 models):** Independent provider backup (`Nemotron-3.5-Super-VL:free`, `Gemma-4:free`).

### F. Deterministic Geometric & Anti-Loop Guardrails
- **Bottom-Anchored Choice Geometry:** Whether an event has 2, 3, 4, or 5 choices, Uma Musume anchors the bottom button at `y = 0.698` and steps upward by `0.103`. `compute_event_choice_coords()` calculates `y = 0.698 - (total_choices - choice_index) * 0.103` for pixel-accurate clicks on every event size.
- **Per-Turn Anti-Loop State:** `main.py` tracks `backed_out_of_lessons` so the agent cannot enter an infinite `Career Home ↔ Lessons` loop when Performance Points are insufficient.

---

## 4. File-by-File Code Walkthrough

| File | Responsibility |
| :--- | :--- |
| **`main.py`** | Entry point & control loop (`Advisor` dry-run mode, `--auto` autopilot mode, `--test-image` offline tester), 5-tab training scanner, `rich` terminal UI, and anti-loop guardrails. |
| **`brain.py`** | `UmaBrain` wrapper around `google-genai`: JPEG downscaling/cropping, pixel-energy prompt injection, 6-turn sliding memory, Pydantic JSON validation, and multi-model fallback. |
| **`prompts.py`** | Domain-engineered `SYSTEM_PROMPT` encoding *Agnes Tachyon* stat targets, Support Logo vs. NPC visual rules, *Our Grand Concert* Song meta priority, and the 16-state valid action map. |
| **`capture.py`** | Locates the `Umamusume` window (`pygetwindow`), grabs fast framebuffers (`mss`), measures exact pixel Energy %, and detects which training button is currently elevated (`Failure X%` edge contrast). |
| **`controller.py`** | Normalized `(0.0–1.0)` window-relative coordinate map (`coords.json`), bottom-anchored 2–5 choice calculator, human-like mouse movement + pixel jitter, and `pyautogui.FAILSAFE`. |
| **`logger.py`** | Automatically records every step into `logs/session_YYYYMMDD_HHMMSS/`: target-annotated JPEGs, stitched 5-panel training comparison collages, `decisions.jsonl`, and `session_report.md`. |
| **`deck_builder.py`** | Pre-run RAG helper combining `deck_knowledge.json` (Global meta ratios & card tiers) + `my_cards.json` (user's owned inventory) to recommend 5 owned cards + 1 MLB Friend Borrow. |

---

## 5. Quick Demo Commands for Presentation

```powershell
cd "C:\Semester 5\Prompt Engineering\Project\uma-ai"

# 1. Pre-run Deck Recommendation for Agnes Tachyon
python deck_builder.py --uma "Agnes Tachyon"

# 2. Safe Live Advisor Mode (press SPACE to analyze & log, no mouse clicks)
python main.py

# 3. Full Autonomous Career Mode (press ESC anytime to stop)
python main.py --auto

# 4. Offline Single-Screenshot Demo (works even without the game open!)
python main.py --test-image "Reference/Screenshot 2026-11-30 101801.png"
```
Every run automatically generates annotated images and `session_report.md` inside `logs/session_<timestamp>/` for presentation slides!
