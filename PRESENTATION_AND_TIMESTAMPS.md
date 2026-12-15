# How the Program Works & Video Timestamps (`Video Project 3.mp4`)

- **Scenario & Character:** *Our Grand Concert* — `[tach-nology] Agnes Tachyon`
- **Final Result:** **1st Place URA Finale Champion** | **`UF6` Speed (~1,460+)** | **`S+` Power (~1,080+)** | **`304,710` Fans** | **`2,355` Skill Points**

---

## 1. How the Program Works *(Step-by-Step Pipeline)*

The program runs an autonomous **Capture → Analyze → Decide → Click → Log** loop in Python (`main.py`):

### Step 1: Window Capture & Pixel Sensors (`capture.py`)
1. Finds the `Umamusume` PC window (`1920×1080`) using `pygetwindow` and captures live frames in memory using `mss`.
2. Runs fast `<1 ms` pixel checks before calling the AI:
   - **Energy Bar Sensor:** Reads RGB color saturation across the Energy bar (`0–100%`) so the AI gets an exact percentage.
   - **UI & Badge Sensors:** Detects notification badges (`Lessons` pink `!` badge and `Light Hello` Friend badge), detects which training tab is currently raised (`Failure X%` badge), and recognizes fixed UI gates (`Inspiration GO!`, `Concert Hub`, `Race Day`, `Full-Screen Concert MV`, and `Complete Career`).

### Step 2: Visual Preprocessing & 5-in-1 Training Batching (`brain.py` & `main.py`)
- **Single-Screen Decisions:** Compresses the dual-pane window (`Left Gameplay + Right Event Choices/Log`) into a compact `1024px` JPEG so the VLM can read both the active screen and exact event choice effects simultaneously.
- **5-in-1 Training Batch (`scan_training_batch`):** Whenever the Training menu opens, the program previews all 5 trainings (`Speed`, `Stamina`, `Power`, `Guts`, `Wit`) in `~1.1s`, crops each preview, pastes a **2× magnified zoom inset** of the Support Card column so small stat logos and `!` hints are crystal clear, and sends **all 5 images together in 1 API call**.

### Step 3: Prompt Engineering & Multimodal Reasoning (`prompts.py` & `brain.py`)
1. **Domain System Prompt (`prompts.py`):** Encodes *Our Grand Concert* Career strategy for Agnes Tachyon:
   - **Training Priority:** `2+ Rainbows` → `Stacked (! hint + 2+ real stat-logo cards)` → `Solo Rainbow` → `Most real stat-logo cards` (ignoring blank non-deck NPC circles).
   - **Energy Management:** Uses `Light Hello` Recreation (`recreation_pal`) or `Rest` when Energy drops low so high-stat trainings don't fail.
   - **Grand Concert `Lessons`:** Prioritizes `+15%` Friendship Training Effectiveness songs in Junior Year, then `Training Skill Pt Gain` and stat-gain songs in Classic/Senior Year, while balancing excess tokens on Techniques.
   - **Event Choices:** Reads exact stat/energy rewards directly from the right-hand `Choices` panel.
2. **Structured JSON Output + Short-Term Memory (`brain.py`):** Passes the last 6 decisions as context and enforces a Pydantic `AgentDecision` JSON schema (`observed_state`, `reasoning`, `action`, `choice_index`, `total_choices`, `confidence`) across a multi-model pool (Gemini Flash / Gemma 4 / Gemini Live / OpenRouter Vision).

### Step 4: Window-Relative Mouse Control (`controller.py`)
- Converts the chosen `action` into normalized `(0.0–1.0)` window-relative coordinates from `coords.json` (plus dynamic bottom-up math `y = 0.698 - (total - choice) * 0.103` for 2-to-5 choice events and dynamic green button centering for `Next` / `OK`).
- Moves the cursor smoothly with slight human-like pixel jitter (`±4 px`) and includes an instant `ESC` / top-left corner stop switch.

### Step 5: Automatic Documentation Logger (`logger.py`)
- Every decision saves a target-annotated screenshot (or a **5-panel stitched training comparison image** highlighting the winning choice in green) along with the AI's reasoning into `logs/session_<timestamp>/session_report.md` and `decisions.jsonl`.

---

## 1B. File-by-File Code Guide *(Open in This Order in VS Code)*

### 1. `main.py` — Main Control Loop & Terminal Dashboard
- **`main()`:** Parses CLI flags (`--auto` for Autopilot, default for Advisor Dry-Run, `--test-image` for single-screenshot testing) and runs the continuous `while True` game loop (`ESC` stops anytime).
- **`scan_training_batch()`:** When on the Training sub-screen, detects which tab is already selected, clicks the other 4 tabs once (`~1.1s` total) to capture all 5 previews, sends all 5 to `brain.decide_training_batch()`, and clicks the winning training (or `Back` if Energy `<35%`).
- **`render_decision()`:** Displays the live `rich` terminal box (Active Model, Screen Type, Turn, Energy %, Mood, Stats, Chosen Action, and AI Reasoning).
- **Turn State Tracking:** Tracks `backed_out_of_lessons`, `cancelled_lesson_cards`, `pal_outings_used`, and `spent_end_lessons` so the bot spends Performance Points proactively without repeating screens.

### 2. `capture.py` — Screen Capture & `<1 ms` Pixel Sensors ("The Eyes")
- **`WindowRect` & `find_game_window()`:** Uses `pygetwindow` to find the `Umamusume` window and convert `(0.0–1.0)` relative coordinates to screen pixels.
- **`capture_window()`:** Uses `mss` to capture fast RGB screenshots directly in memory.
- **`measure_energy_percent()`:** Scans RGB pixel saturation across the Energy bar (`x = 0.232..0.354, y = 0.126`) to calculate exact `0–100%` Energy.
- **`detect_selected_training()` & `is_training_select_screen()`:** Checks contrast inside the `Failure X%` pill (`y = 0.728..0.743`) to see which of the 5 training buttons is currently raised so the scanner never double-clicks it.
- **UI & Badge Detectors:** `detect_lessons_badge_action()` (pink `!` on Lessons), `has_pal_recreation_badge()` (pink Friend badge for Light Hello), `is_concert_hub_screen()`, `is_goal_race_day_screen()`, `is_inspiration_go_screen()`, `detect_centered_green_next_y()`, `detect_right_modal_green_ok_y()`, `detect_fullscreen_mv_action()`, and `is_complete_career_hub()`.

### 3. `prompts.py` — Prompt Engineering Strategy ("The Rules")
- **`SYSTEM_PROMPT`:** The domain-engineered instruction prompt teaching the VLM how to play *Our Grand Concert* with Agnes Tachyon:
  - Target stats (`Speed 1200+`, `Power ~1000`, `Stamina 500–600`, `Wit 600–1000+`, `Pace Chaser`).
  - Support Card visual hierarchy (`2+ Rainbows` → `Stacked ! hint + 2+ stat-logo cards` → `Solo Rainbow` → `More stat-logo cards`, ignoring blank NPC circles).
  - Grand Concert `Lessons` rules (`+15%` Friendship Bonus songs in Junior Year → `Training Skill Pt Gain` & stat-gain songs in Classic/Senior Year; highest-token balancing on green Techniques).
  - Reading exact event rewards from the right-hand `Choices` panel + mapping all 16 UI screen types to valid action names.

### 4. `brain.py` — Multimodal LLM Engine & Multi-Model Router ("The Brain")
- **`ObservedState` & `AgentDecision` (Pydantic Models):** Defines the strict JSON output schema (`screen_type`, `turn_info`, `energy_percent`, `mood`, `stats_summary`, `reasoning`, `action`, `choice_index`, `total_choices`, `confidence`).
- **`UmaBrain._encode_jpeg_bytes()`:** Compresses frames to fast JPEGs and, on training scans (`magnify_support_stack=True`), crops and pastes a **2× magnified zoom inset** of the right-side Support Card column so tiny `8×8px` stat logos are clear to the VLM.
- **`decide()` & `decide_training_batch()`:** Injects pixel-measured Energy %, badge hints, and 6-turn sliding memory (`self.history`), then requests a structured JSON decision for 1 screen or all 5 trainings at once.
- **`_normalize_decision()`:** Combines VLM reasoning with deterministic pixel checks (e.g., guaranteeing `View Results` in paddocks and exact `Complete Career` verification).
- **`_call_with_fallback()` & `_invoke_single_backend()`:** Sticky multi-provider rotation with 120s cooldowns across **Gemini Flash/Flash-Lite REST**, **Gemma 4 31B**, **Gemini Live WebSockets** (audio-transcript parser `_parse_live_transcript()`), and **OpenRouter `:free` Vision**.

### 5. `controller.py` & `coords.json` — Mouse Automation ("The Hands")
- **`coords.json` & `DEFAULT_COORDS`:** Stores normalized `(0.0–1.0)` `(x, y)` button coordinates relative to the window so it adapts to window position.
- **`compute_event_choice_coords()`:** Calculates exact button heights for 2, 3, 4, or 5-choice events using Uma Musume's bottom-anchored spacing (`y = 0.698 - (total - index) * 0.103`).
- **`GameController.perform_action()`:** Moves the mouse smoothly (`easeOutQuad`) with `±4 px` random human-like jitter and clicks (or prints `[DRY RUN]` in Advisor Mode), protected by `pyautogui.FAILSAFE`.

### 6. `logger.py` — Automated Presentation & Audit Logger
- **`SessionLogger.log_single()`:** Draws a red/green target bullseye at the exact clicked coordinate and saves `step_NNN_<screen>_<action>.jpg`.
- **`SessionLogger.log_training_batch()`:** Stitches all 5 previewed trainings (`Speed | Stamina | Power | Guts | Wit`) side-by-side into one comparison image with a bright green border around the chosen workout.
- **`_append_records()`:** Appends structured JSON lines to `decisions.jsonl` and human-readable Markdown with embedded images to `session_report.md`.

### 7. Supporting Tools (`calibrate.py`, `deck_builder.py`, `deck_knowledge.json`, `my_cards.json`)
- **`calibrate.py`:** Interactive helper to hover over buttons and press `SPACE` to record custom window-relative coordinates into `coords.json`.
- **`deck_builder.py` + `deck_knowledge.json` + `my_cards.json`:** Pre-run RAG tool that combines Global meta deck ratios/card tiers (`deck_knowledge.json`) with the player's owned cards (`my_cards.json`) to recommend a 6-card deck (5 owned + 1 Friend Borrow).

---

## 2. Key Video Timestamps *(Shifted by `+10:06` for Code Explanation Intro)*

| Timestamp | Section / Career Milestone |
| :--- | :--- |
| **`00:00:00`** | **Code & Architecture Walkthrough** (`main.py`, `capture.py`, `prompts.py`, `brain.py`, `controller.py`, `logger.py`) |
| **`00:10:11`** | Launching `python main.py --auto` in VS Code terminal |
| **`00:10:36` – `00:11:41`** | Junior Pre-Debut Turn 1 & first 5-in-1 Training Batch scan (`Wit` with 3 partners + `!` hint) |
| **`00:13:56`** | Automatic Grand Concert Tutorial exit (`"That's all, thank you."` → `"Yep!"`) |
| **`00:18:25`** | **Junior Make Debut** (`Race!` → `View Results` → 1st Place) |
| **`00:20:59`** | First Rainbow Training on Speed (`Junior Year Late Aug`) |
| **`00:22:06`** | Grand Concert `Lessons`: learning Friendship Bonus song *"Run n' Run!"* |
| **`00:26:20`** | Multi-Provider Auto-Rotation (`OpenRouter Nemotron-3.5-Super-VL:free`) |
| **`00:30:10` – `00:30:31`** | **1st Concert** (`Concert Hub` → 3D stage skip → `GREAT SUCCESS`) |
| **`00:34:06` – `00:34:52`** | Learning Song *"Run for Our Dream!"* (`SP Gain +2`) & **G2 Yayoi Sho** |
| **`00:36:45` – `00:38:11`** | Classic Year **Inspiration (`GO!`)** & **1st Place in G1 Satsuki Sho** |
| **`00:41:14`** | **G1 Japanese Derby** |
| **`00:44:00`** | Automatic switch to `Gemini 3.8 Live` WebSocket backend |
| **`00:47:15`** | **2nd Concert** & **Classic Year Summer Camp** (`00:48:06`–`00:50:21`) |
| **`00:52:11`** | **G1 Kikuka Sho** (3,000m Long race cleared) |
| **`00:55:48`** | **3rd Concert** (`GREAT SUCCESS`) |
| **`01:01:10` – `01:02:24`** | **G1 Osaka Hai** & Senior Year **Inspiration (`GO!`)** |
| **`01:07:11` – `01:10:31`** | **G1 Takarazuka Kinen** & **4th Concert** (`01:10:06`, `GREAT SUCCESS`) |
| **`01:14:06` – `01:18:06`** | **Senior Summer Camp** (`1,202 UG` Speed reached + Double Rainbow Speed at `01:16:35` + Song *"Dream Sky"*) |
| **`01:21:24`** | **`Light Hello` Recreation Outing** (Energy + Mood + Performance Points recovery) |
| **`01:28:04` – `01:30:11`** | **G1 Tenno Sho (Autumn)** (1st Place) |
| **`01:35:40` – `01:38:11`** | **G1 Arima Kinen** (1st Place by 7 lengths — `1,326 UF2` Speed, `1,017 S` Power) |
| **`01:38:29` – `01:40:54`** | **Grand Concert Finale** & Full-Screen 3D MV Auto-Skip (`≡` Burger → `Skip` → `OK` at `01:40:48`) |
| **`01:42:22` & `01:46:42`** | **URA Finale Qualifier** (1st) & **URA Finale Semifinal** (1st) |
| **`02:01:36` – `02:03:46`** | **URA Finale Finals Championship (1st Place)** & **`Complete Career` Final Hub** (`UF6` Speed, `S+` Power, `304,710` Fans, `2,355` Skill Pts) |
