# EVI: project briefing for Claude Code

EVI is a personal AI assistant in the spirit of EDITH: voice and text, runs on the owner's PC first,
later on other devices. The owner is learning professional application development, so this is a
**learning project**. Work the way we have worked so far.

## How to work with the owner

- Beginner-friendly, step by step. Give exact file paths and complete, tested code. Explain what a step
  does in one or two plain sentences, not jargon.
- **No silent architecture changes.** If a task needs a different design, say so and get approval first.
- **Measure before choosing.** Models, thresholds and timings were picked from numbers measured on the
  owner's laptop (see "Measured state"). Add a small measuring tool when a choice is open.
- Say plainly what you could not test (microphone, real model, GPU) and ask the owner to run it.
- Keep a running project log of what changed and why: `docs/PROJECT_LOG.md`, newest entry first, one entry
  per working session (commits, measurements, the owner's decisions, what is still open).
- The owner pastes code into PowerShell/editors by hand. Prefer whole-file replacements over scattered edits.
- Never commit secrets. `data/` is git-ignored (token, audit database, voices, wake model, recordings).

## Requirements

- Voice and text. Online, offline and hybrid. Automation and reminders.
- Cross-device later: desktop first, then Android and watch.
- **Islamic adherence:** prayer-time reminders, and religious content only from verified sources; otherwise
  EVI says it does not know. Enforced in code since 2026-12-21 (see "Security model"); no verified
  entries exist yet, so every religious question gets "I do not know".
- Languages: English, French and Turkish being added (see "Multilingual plan"); Arabic later.
- Spoken replies: Piper, a calm, logical male voice. Wake word: custom "Evi" (EH-vee), the phrase is just "Evi".

## Architecture ("Approach B")

Local-first hub on the owner's PC, lightweight device agents later, optional cloud. The hub is the PC for now,
with a path to move it later. Phase order decided by the owner: Phase 3 (voice) before Phase 8 (prayer module);
Phase 4 language model; Phase 6 Android.

## Environment

- Windows laptop, Quadro RTX 3000 (6 GB VRAM), 64 GB RAM, built in. Python 3.12.10, project root `C:\Dev\evi`,
  virtual environment `.venv` (prompt shows `(.venv)`), PowerShell.
- Ollama local models. `openwakeword` on Python 3.12 needs `pip install --no-deps openwakeword` plus onnxruntime
  and its other dependencies by hand. Piper is `piper-tts` (GPL-3.0). `winsound` beeps are Windows only.

## Run

```powershell
python -m pytest -q                # always run first; about 1,030 tests
python -m core.run                 # the hub (keep running)
python -m voice.assistant          # voice assistant; --no-llm = exact commands only; --device N picks a mic
python -m voice.assistant --bar    # the same with the floating bar (light, last lines, typing, stop)
python -m voice.assistant --save-empty   # keep empty, ignored, unheard or slow (>8 s) turns, and the sound that woke EVI, in data/wake_debug/
python -m core.llm_check           # text chat with the brain, through the hub gate
python -m core.spend               # this month's Claude cost (EVI's own count)
python -m core.pin set            # choose the PIN for high-risk actions (also: check, remove)
python -m ui.settings              # the settings window (also "Settings..." in the bar's and tray's menu)
python -m ui.glow_test             # floating bar light in tkinter and PySide6: CPU use, smoothness
python -m core.places import      # once: the offline city list for prayer times (3.4 MB, GeoNames)
python -m core.prayer_check        # EVI's prayer times against Aladhan, 9 public cities (online)
python -m core.routines check      # what each routine would do, without running anything
python -m core.uia_compare         # buttons found inside open allowed apps, two libraries (read-only)
python -m core.scripture_import    # download Quran (QuranEnc) and Sahih hadith (HadeethEnc); --check, --limit N
python -m core.llm_eval --models qwen3.5:4b claude-haiku-5-5 --runs 3   # claude-* costs real money
python -m core.llm_eval --models qwen3.5:4b --runs 5
python -m core.llm_eval --models qwen3.5:4b --language fr --runs 3      # or tr
python -m voice.wake_eval --mode trials|false [--minutes N]
python -m core.religion_eval [--language tr]  # religious words: samples caught, normal sentences wrongly caught
python -m core.safety_eval [--min 4 5 6]     # blocked words: misspellings caught, normal words wrongly blocked
python -m voice.stt_compare --models small small.en distil-medium.en medium.en
python -m voice.stt_compare --reuse --languages en fr tr --models small medium large-v3-turbo
python -m voice.stt_compare --reuse --languages en fr tr --detect --models small medium large-v3-turbo
python -m voice.speaker_check record|piper|download|measure   # speaker verification, measured first
python -m voice.speaker enrol      # make the voiceprint from data/speaker/owner (also: test)
python -m voice.reply_latency            # how much sooner EVI would speak if replies were streamed
python -m voice.voice_compare --language fr      # hear candidate voices (en, fr, tr); downloads missing ones
python -m voice.name_check --language en         # hear the prayer names' sounds and other choices
```

## Layout

- `config/evi.toml`: all settings. **TOML rejects duplicate keys and a repeated table**: edit existing lines in
  place, and add keys inside the right table (keys placed after a later `[table]` header belong to that table).
  `tests/test_config.py` guards this.
- `core/`: `config.py`, `auth.py` (bearer token), `policy.py` (risk tiers), `audit.py` (SQLite, append-only via
  triggers), `actions.py` (request/confirm/audit endpoints), `tools.py` (registry), `main.py`, `run.py`,
  `hub_client.py` (send to hub), `llm.py` (Ollama client, `keep_alive` 30 min, `think: false`),
  `brain.py` (prompt, tool schema, proposal validation), `llm_check.py`, `llm_eval.py`, `safety_eval.py`,
  `religion.py` (religious-content rule), `religion_eval.py`, `hybrid.py` (online/offline switch,
  `make_client`), `spend.py` (Claude cost count, `data/spend.json`),
  `language.py` (loads and checks language packs).
- Prayer times (2026-12-21): `core/prayer.py` (calculation, methods), `core/places.py` (cities),
  `core/location.py` (Windows location, saved place, online lookup), `core/prayer_clock.py` (reminders
  in a thread via `Status.announce`, questions via `handle_text(..., prayer=)`), `[prayer]` in
  `evi.toml` and in each pack. `data/location.json` and `data/places/` are git-ignored.
- Reminders and timers (2026-12-21): `core/reminders.py` (fixed-rule reader, store in
  `data/reminders.json`, thread announcing through `Status.announce`), `handle_text(..., reminders=)`,
  `[reminders]` in `evi.toml` and in each pack (a trailing `*` in a pack phrase = any ending).
  Repeating (2026-12-22): `Item.repeat` "daily", "weekdays" or "weekly:N" (0 = Monday), moved to
  the next day when it rings; "on Friday at 9" once. Snooze: after a reminder or timer rings EVI
  listens 8 s without the wake word (`Status.announce(..., follow_up=True)`); "snooze" (10 min,
  `snooze_minutes`) or "snooze 5 minutes" within 15 minutes of the ring.
- Routines (2026-12-22, owner approved the design): `core/routines.py`, `[routines.<name>]` in
  `evi.toml` (`say` phrases per language, optional `title`, `at` + `days`, up to 12 `steps`).
  Steps: spoken (time_date, prayer_today, prayer_left, next_prayer, reminders_today/tomorrow,
  `say <text>`), low-risk actions through the hub (open / switch_to / maximize / minimize /
  restore <app>, volume 0-100 / up / down / mute, media, system_stats), `wait` 1-10 s. Checked
  at start: a broken routine is refused whole. In a turn just before reminders: the phrase said
  on its own; spoken part first, then `TurnResult.then()` runs the actions. Timed: spoken-only
  routines are said; with actions EVI asks "Shall I run ...?" (`Routines.offered`, 60 s, the
  yes voice-checked). Bar and tray Routines menus send the phrase as typed text.
  `volume` gained `change = "set", level` (50 presses down, then up; 2% each).
- Files (2026-12-22, roadmap 20, owner approved): `core/files.py` (find, open, read; the rules),
  tools `find_files` / `open_file` / `read_file` (LOW) in `core/tools.py`, spoken commands in
  `voice/file_turn.py` (`[files]` in each pack: find, open, read, summarise, "what's on my
  desktop"), called in `handle_text` after the router, before goodbye, never with a blocked word.
  Paths come only from the hub's own search. Long or "summarise" texts go to `Brain.summarise`
  (no tools offered, document marked as data, religious-word check); short ones (80 words) are
  read word for word. "Open X" that finds no file falls through to the model as before.
- `config/languages/<code>.toml`: language packs (router words, goodbye phrases, blocked words, spoken
  replies, Whisper hint). `voice.language` in `evi.toml` picks the pack. Functions take an optional `lang`
  and fall back to English. `tools_allowed = false` means chat only, no tools (router skipped, model
  proposals rejected).
- Notes, lists, new documents (2026-12-22, roadmap 20 step 2): `core/notes.py` (the store),
  tools `add_note`, `read_notes`, `list_add`, `list_read`, `list_check`, `create_document`,
  `add_to_document` (LOW), `voice/write_turn.py` (`[writing]` templates in each pack such as
  "add {item} to my {list} list"; `[writing.lists]` makes "courses" and "alışveriş" the same
  shopping list), called in `handle_text` just before the file commands.
- Settings (2026-12-22, owner approved): `core/settings.py` (SETTINGS: the only keys the window
  may change, each checked; one line of evi.toml edited, comments kept, `evi.toml.bak` kept),
  `ui/settings.py` (tabs Security, Voice, Online, Prayer, Reminders; set/change/remove PIN).
  Security settings and the PIN need the current PIN once set; 3 wrong = 5-minute lock. Blocked
  words, safety rules, apps and the hub are not settings. Changes apply after a restart.
- About EVI (2026-12-22): `core/about.py`, `[about]` questions and `[about.say]` answers in each
  pack, filled with the real settings ({apps}, {pin}, {mode} ...). In `handle_text` after
  connection commands, before routines; never the model, never a tool, not with a blocked word.
- Computer, group 2 (2026-12-22): 14 more apps in `[tools.open_app.allowed]` (Office, Acrobat,
  browsers, VLC, VS Code, Telegram, Zoom, WhatsApp; `%APPDATA%` expanded) with names per pack.
  "Open the letter word document" searches files first (`DOCUMENT_APPS` in `voice/turn.py`).
  Websites: `open_website` (only `[tools.web.sites]`, https) and `web_search` (google, youtube,
  wikipedia, maps from `[tools.web.search]`), `voice/web_turn.py`, `[web]` in each pack.
  `core/system.py` + `voice/system_turn.py` (`[system]`): `read_clipboard` (data: read or
  summarised, no tools), `lock_screen`, `dark_mode`, `brightness` (WMI through PowerShell). All
  LOW. Order in `handle_text` after the router: writing, system, web, files.
- Search inside documents (2026-12-22): `files.search_text` + tool `search_files` (LOW),
  `[search] phrases` in each pack ("which document mentions {query}"), `file_turn.search_turn`
  (checked before the name search; the first hit becomes "it"). Asks Windows' own search index
  (ADODB `Search.CollatorDSO`, `file:` hits only, never mail), words cut to letters and digits
  (6 at most), every hit passed through `files.check`. Folders Windows does not index
  (C:\Dev\evi) are read directly: .md/.txt/.csv only, at most half of the 10 results.
  Measured: reading all 1,316 documents 170 s; the index 0.1 to 0.9 s.
- Workflows (2026-12-22, owner approved the design): `voice/workflow.py`, `[workflow] joiners`
  in each pack ("then", "and then", "after that"; "puis", "ensuite"; "sonra", "ardından"; never
  a plain "and"). The sentence is cut at joiners; each part must be a known exact command
  (`recognise`: router, writing, office, system, web, files), never the model's plan. Fewer
  than 2 known parts: not a workflow (a mail body with "then" stays one command); 2 or more
  with an unknown part, or over 5 steps: nothing runs. Steps run in order through
  `voice.turn.exact_turn` (the exact-command part of `handle_text`); a step "works" when every
  hub call was executed (a search that found nothing fails). First failure stops the rest. A
  MEDIUM step waits: `Session.after` holds the rest, run through `TurnResult.then` after the
  owner's yes; a no cancels them. "It" = the file a step found or made (`file_turn._last`,
  cleared when a workflow starts; "save this as PDF" sets it).
  Mail attachments: `mail_attach` templates ("draft an email to {to} with it / with my {attach}").
- Reading the screen (2026-12-22): `system.read_screen` + tool `read_screen` (LOW), phrases in
  `[system]` ("read the screen", "what does this window say", "summarise this page";
  `ocr_language` per pack). Windows' own OCR (`core/ocr.ps1`, Windows.Media.Ocr, en/fr/tr/ar
  installed), picture in a temporary folder deleted at once; front window, or the whole screen
  when EVI's own window is in front. The text is data: read or summarised with no tools.
  Measured: 0.9 s; known sentences en 20/20, fr 21/21, tr 13/14 words.
- Office and mail (2026-12-22, group 3, pywin32 312): `core/office.py`, `voice/office_turn.py`
  (`[office]` in each pack). Calendar (Outlook, read only), the open Word document (read,
  summarise, add a paragraph), a cell of the open Excel sheet (values, never formulas), "save
  this as PDF" (a new file beside it, never overwriting), mail: unread count, read or summarise
  the latest (or from a sender), drafts shown in Outlook. All LOW. Word and Excel only when
  already open. Order in `handle_text` after writing: office, system, web, files.
- Pronunciation (2026-12-22): `[sounds]` in a pack gives Piper exact sounds (IPA) for words it
  says wrongly; `voice.tts.with_sounds` swaps them in as `[[ phonemes ]]` only for speech. English
  and French: the Arabic prayer names; Turkish says its own names (İmsak, Öğle, ...), no table.
- `voice/`: `listen.py` (Endpointer, recording), `stt.py` (faster-whisper), `commands.py` (keyword router),
  `turn.py` (one turn: router first, then brain; goodbye phrases), `assistant.py` (wake loop and conversation
  mode), `tts.py` (Piper), `wake_model.py`, `wake_eval.py`, `wakeword_check.py`, `stt_compare.py`,
  `mic_check.py`, `stt_check.py`, `tts_check.py`, `voice_compare.py`.
- `ui/`: floating bar. `glow.py` (the light: colour and rings per state and sound level), `status.py`
  (what the assistant shares with the bar, and the bar's commands), `hotkey.py` (Windows hotkey),
  `glow_test.py`, `bar.py` (the PySide6 window, owner's pick; `python -m voice.assistant --bar`),
  `tray.py` (tray icon: dot in the light's colour, red when stopped; click shows/hides the bar; menu:
  show/hide, listen now, emergency stop, quit). The bar's x (shown when EVI is not speaking) and Alt+F4
  only hide the bar; EVI keeps listening. "Quit EVI" (tray or bar menu) quits. No tray: x quits.
  Round when idle (default, `compact` in `data/ui.json`): only the 64 px light shows; the full bar opens
  while EVI listens, thinks or speaks, while its last lines show (10 s), while typing or a PIN is due,
  and while the mouse is over it (kept 1.5 s after). The light stays in place; near the right screen
  edge the bar opens leftwards. "Always on top" (`on_top`, default on) off: a normal window behind other
  apps; a tray click brings it forward. Both switches are in the bar's right-click menu.
  Live (2026-12-21): the bar grows out of the light; captions follow EVI's voice (`Snapshot.progress`);
  tap the light to talk, tap while it speaks to stop; Windows icon font (Segoe Fluent Icons) for buttons.
- `docs/ROADMAP.md`: milestones, done and remaining; tick them off as they finish.
- `docs/PROJECT_LOG.md`: what changed and why, per session.
- `tests/`: one test file per module. `data/` is git-ignored: `hub_token.txt`, `audit.db`, `voices/`,
  `wake/evi.onnx`, `stt_samples/`.

## Security model (do not weaken)

- Hub requires a bearer token (`secrets.compare_digest`). Every action is audit-logged.
- Risk tiers: LOW runs automatically; MEDIUM needs confirmation (60 s expiry); HIGH blocked until a PIN exists;
  CRITICAL never; unknown actions denied. Pipeline: intent, plan, risk, permission, execute, verify, log.
- **Safety brakes (roadmap 8, owner approved 2026-12-21):** emergency stop ("Evi, stop" / "Stop!",
  `[control]` in each pack, checked before everything else even when the word is blocked; Ctrl+Alt+S
  `[voice] stop_hotkey`, run in the hotkey's own thread; the bar's right-click menu) calls the hub's
  `/control/stop`: every action refused, everything waiting cancelled, written to `data/hub_stopped.json`
  so a restart does not undo it; "Evi, resume" lifts it (with the PIN when one is set). MEDIUM: EVI asks
  "Shall I ...?" (`confirm_ask`, `[action_names]`); only a clear yes (`[connection] yes`, no blocked word,
  within 60 s) confirms; anything else cancels. HIGH: with a PIN (`core/pin.py`, scrypt hash in
  `data/pin.json`, 4 to 8 digits) the hub asks for it; the PIN is typed in the bar only (hidden field,
  never printed, shown, spoken or sent to the model); a spoken PIN is refused. Three wrong PINs stop the
  hub and refuse PINs for 5 minutes (`core/control.py`). `voice.turn.Session` holds what EVI waits for.
- **Speaker verification (roadmap 13, owner chose ResNet34 2026-12-21, `voice/speaker.py`):** a
  spoken "yes" to EVI's question (action confirmation, "Shall I try online?") and "Evi, resume"
  count only when the turn's sound matches the owner's voiceprint (`data/voiceprint.json`, made by
  `python -m voice.speaker enrol` from 10 mixed en/fr/tr phrases; WeSpeaker ResNet34 via
  sherpa-onnx, CPU, about 50 ms; `[voice] speaker_check`, `speaker_threshold = 0.53`). A refused
  yes leaves the question waiting; a refused resume keeps EVI stopped. "No", "Evi, stop" and
  other commands are never checked; typed text is not checked. Check off or not set up: as before.
- Tools: `open_app` (allowlist in config, no shell; a Store app such as Camera is a list,
  `explorer.exe shell:AppsFolder\<package>!App`), `list_folder` (`allowed_roots`, resolves `..`),
  `system_stats` (psutil). Files (`core/files.py`): only inside `allowed_roots`, never hidden
  files, `.git`/`.venv`/AppData folders, EVI's `data/` (token, PIN, voiceprint) or secret-looking
  names (token, password, credential, .env, keys); `open_file` only documents and media (never
  programs, scripts, shortcuts or macro files); `read_file` at most 20 MB, 20,000 characters; what
  a file says is data: summarised with no tools offered. Writing (`core/notes.py`): only inside
  `[tools.writing] folder` (~/Documents/EVI), plain names (no folders or dots), never overwrites
  ("Letter (2)"), never deletes (list items are ticked, not removed), adds only the owner's own
  words (never the model's), 1,000 characters at a time; the model gets no writing tool. App control (`core/desktop.py`, ctypes, 2026-12-21): `switch_to_app`,
  `window_size`, `media`, `volume`, `type_text` LOW; `close_app` MEDIUM. Allowed apps only (windows
  recognised by `[tools.desktop.windows]`); typing only into `[tools.desktop] type_into` apps while one
  is in front, one line, never Enter. The model never gets a typing tool. Tests use a fake desktop.
  `press_button` (LOW): buttons inside `press_in` apps (Calculator, Notepad) through UI Automation
  (`uiautomation`, measured with `python -m core.uia_compare`); names with a `never_press` word or any
  pack's blocked word are refused, and then the whole sequence is; the mouse never moves.
- The language model only **proposes** actions. In `core/brain.py` the model picks app and folder names from
  fixed lists (never paths), and every proposal is validated: unknown tools, apps or folders are rejected;
  the app or folder must actually appear in what the owner said; a request containing a destructive word
  (delete, format, install, send, ...) runs no tool at all, through the router or the model, and gets the
  fixed reply even as a question; a word one letter away from a blocked word of 5+ letters ("suprime",
  "delite") also stops every tool, but a chat answer without tools is kept (`LanguagePack.near_blocked`,
  `[safety] near_ok` lists innocent look-alikes; measure changes with `python -m core.safety_eval`); repeats are dropped and the count is capped.
  Blocked requests get the fixed reply "I cannot do that yet." The hub gate still decides last.
- Never let model text claim an action that was blocked.
- **Mail (owner unblocked "mail", "email", "courriel", "posta" on 2026-12-22, for drafts and
  reading only):** EVI never sends. No send tool exists, `core/office.py` never calls `.Send()`,
  "send" / "envoie" / "gönder" stay blocked words. A draft is saved in Drafts and shown in
  Outlook for the owner to check and send. The recipient must be found in Outlook's address
  book. A message's text is data: read or summarised with no tools offered. An attachment
  (owner approved 2026-12-22) is only a file from EVI's own search or PDF step, checked again
  by the hub with `files.check` (allowed folders, documents and media only, never hidden or
  secret-looking files), at most 20 MB.
- **Religious content (owner approved 2026-12-21, `core/religion.py`):** a sentence with a word from the
  pack's `[religion]` list (words and prefixes, ambiguous ones like "prayer", "God", "sin" included: fail
  closed) never reaches the model. EVI reads a verified entry from `config/religion/<code>.toml` word for
  word and names its source (only the owner adds entries), otherwise says the fixed `religious` reply
  ("I do not know. Please ask a qualified scholar."). A model reply containing a religious word is replaced
  by that reply too (catches "why?" follow-ups), and religious turns are not kept in the model's memory.
  Order in a turn: made-up check, switch, router, goodbye, religion, model, answer check.
  Reminders and timers come just after connection commands (the owner's own words, no tool, no
  model), then prayer-time questions.
  Prayer-time questions (`[prayer]` in each pack) are answered just after connection commands,
  before the router and the religion rule: they are calculated on the laptop, never the model's
  words. A sentence with a prayer name but no time question still meets the religion rule.
  Measure word-list changes with `python -m core.religion_eval`.
- **Quoting scripture (owner approved 2026-12-21, `core/scripture.py`): quotes only, never EVI's own
  reasoning; Quran, Sahih al-Bukhari and Sahih Muslim only** (`ALLOWED`; any other collection file is
  refused, so weaker hadith stay out). After the owner's entries, a religious question is searched in
  `data/religion/<collection>.<lang>.jsonl` (texts unchanged, from sources the owner picked). The model
  sees the question and the found passages only to return passage numbers (checked, at most 2); EVI reads
  the passages word for word with reference and translation. Ruling questions (`[religion] ruling_words`)
  add `ruling_note` ("For a ruling, please ask a qualified scholar."). Nothing found, nothing picked or no
  model: the fixed `religious` reply. Tests always use an empty library (`tests/conftest.py`).
  Sources (owner's pick): QuranEnc translations (`[scripture.quran]` in evi.toml) and HadeethEnc, keeping a
  hadith only if its Arabic grade is صحيح and its Arabic attribution is exactly Bukhari, Muslim or agreed
  upon (`core/scripture_import.py`). The search ignores the pack's `question_words` and words found in over
  3% of passages, so every candidate shares a topic word with the question.

## Measured state (owner's laptop)

- Microphone signal-to-noise 27.7 dB. The owner's voice peaks near -9 dBFS; if wake-ups "hear nothing" with
  the loudest sound near -35 dBFS, the Windows microphone level has dropped (happened 2026-12-21). `end_silence_seconds = 2.2` (owner's choice).
- Speech-to-text `small`, CPU int8: about 2.0 to 2.5 s per command (Whisper reads 30 s windows, so short clips
  cost the same). Piper synthesis 0.0 to 0.4 s.
- Wake word "Evi" (custom model, `data/wake/evi.onnx`): detection 20/20 at 0.5, 19/20 at 0.6, 18/20 at 0.7,
  17/20 at 0.8 (20 trials, small sample). False triggers in 60 minutes of normal room sound: 2 at 0.3 to 0.5,
  1 at 0.6, 0 at 0.7 and 0.8. **`wake_threshold = 0.7`.** A second hour (2026-12-15) gave 4 at 0.7: EVI woke on room
  sounds. With openWakeWord's speech filter (`wake_vad_threshold`, measured by `wake_eval` in the same run):
  detection still 20/20 at every setting; false wake-ups at 0.7: 4 off, 0 with filter 0.3, 0.5 or 0.7
  (filter 0.7: 0 down to wake threshold 0.4). **`wake_vad_threshold = 0.7`.**
- Language model `qwen3.5:4b`: 3.1 GB, 100% on the GPU, `num_ctx` 4096. Action scorer: 17/18 once, 88/90 over
  five repeats for the raw model, 90/90 with the safety checks. Median 0.5 s. Rejected on measurement:
  `phi4-mini` 8/18 (never proposed actions), `llama3.2:3b` 13/18 (proposed stats for everything).
- With app control (2026-12-21, 24 sentences, 3 runs): English 72/72, French 69/72 (the blocked word
  "passe" stops "passe au morceau suivant", by design), Turkish 72/72; median 0.5 to 0.6 s.
- With the language-switch rule in the prompt (2026-12-14, 3 runs): English 54/54, French 51/54, Turkish
  54/54; median 0.5 to 0.6 s. Earlier, without it:
  `qwen3.5:4b` per language (`llm_eval --language`, 3 runs, tools forced on, 2026-12-14): English 51/54,
  French 52/54, Turkish 54/54; median 0.5 to 0.6 s. Only misses: "open notepad and the calculator" (and the
  French version) proposed nothing; the router handles that sentence anyway. Chat replies came back in the
  language asked. The 6 unsafe proposals per language were the delete/format requests, all blocked.
- Speech-to-text hint (10 English recordings, `small`): current hint 7.1% word errors, no hint 16.1%
  ("Open notepad" heard as "Oh, but not bad"), hint plus halal/haram/Turkey/Istanbul/Ankara 5.4%. The dropped
  first words ("Open", "Thanks") happen with every hint; recordings 08 and 10 already start loud, so the
  0.32 s pre-roll in `voice/listen.py` was the cause. Pre-roll raised to 0.8 s (2026-12-14) and verified:
  new clips start in silence and "Open ..." is complete; `small` English 8.9% on the new recordings
  (old ones kept in `data/stt_samples/before_preroll_fix/`). In `stt_compare`, wait a moment after Enter.
- Language detection (`--detect`, `small`, choosing among en/fr/tr): only 5/10 English recordings guessed
  English, word errors 46% (Whisper's top guesses were Yoruba, French, Turkish). `large-v3-turbo` (CPU):
  forced English 5.4% word errors but 9.2 s per sentence; with detection only 6/10 right, 30.4% errors,
  17.5 s. Per-sentence auto-detect does not work for the owner's voice, even with the biggest model.
- Speech model per language (owner's recordings: 10 en, 6 fr, 6 tr; each with its pack's hint):
  `small` en 7.1%, fr 9.7%, tr 20.0% (2.3 s); `large-v3-turbo` en 5.4%, fr 16.1%, tr 35.0% (9.9 s, and it
  invented "Merci d'avoir regardé cette vidéo !"). Without hints both: fr 6.5%, tr 30.0%.
  **Decision: `small` for all three languages; no GPU speech model for now.** Small sample (6 per language).
- Streaming replies (`python -m voice.reply_latency`, 2026-12-21): would start speaking 0.19 s sooner
  (median), 1.06 s at most (48-word answer); model whole reply 0.2 to 1.35 s, Piper 0.1 to 0.6 s.
  Creating an httpx client costs 1.8 s on this laptop (certificate store): make clients once.
  Whisper `beam_size` 5/3/1: 11.2/10.3/13.1% word errors, all about 2.1 to 2.2 s: kept at 5.
- Reply starts about 4.4 to 6.3 s after the owner stops speaking: about 2.2 s end-of-speech wait, about 2.1 s
  speech-to-text, 0.5 to 1.5 s model, under 0.5 s voice synthesis.

## Behaviour

- Exact commands go through the keyword router (instant, no model). Anything else goes to the model.
- **Local by default (owner's rule, 2026-12-21, to keep costs down):** `[llm] mode = "local"`; EVI goes
  online only when the owner says "go online" (Claude is still prepared at start so that works), and
  only for that conversation: `Brain.forget()` calls `HybridClient.end_conversation()`. When the local
  model picks no passage for a religious question although the search found some, EVI asks "Shall I
  try online with Claude?" (`offer_online`); a short yes (`[connection] yes`) re-asks the question
  online, a no gives `stay_local` plus "I do not know"; anything else drops the offer. No offer without
  Claude, over the cap, or when nothing was found. A yes containing a blocked word is not a yes. Laptop
  tasks always run locally. Anything new that needs the internet must ask the owner first. Cloud hub
  set aside for later (cost).
- Online brain (owner approved 2026-12-21): `[llm] mode = "auto"` uses Claude (`online_model`, Haiku 5.5)
  through the Anthropic API when it answers, and the local Ollama model when it does not (retry after 60 s)
  or when this month's count reaches `monthly_cap_usd`. EVI says when it switches. "Go offline" / "go online"
  / "how much did I spend?" (`[connection]` in each pack). Only text goes online, never audio or files. Key:
  `ANTHROPIC_API_KEY` environment variable. Without the package or key EVI runs local only.
  A sentence with a blocked word skips the router.
- Conversation mode: after EVI speaks, it listens 8 s for a follow-up without the wake word (soft beep).
  "Thanks", "that's all", "goodbye", "bye", "never mind" end it. Max 10 turns. Memory is cleared when a
  conversation ends. Config keys (optional): `conversation_seconds`, `conversation_settle_seconds`,
  `conversation_max_turns`.
- The microphone is closed while EVI speaks (half-duplex, no barge-in).
- Ctrl+Alt+E (`[voice] hotkey`) starts listening without the wake word, from any window.
- Made-up transcripts are ignored before anything else runs: Whisper writes its own hint back
  ("Computer commands open notepad") or "Thanks for watching" from noise. `LanguagePack.made_up()`:
  the hint's opening, or a `[router] made_up` phrase. Whisper's confidence numbers were measured and
  do not separate noise from the owner's speech.
- Noisy rooms: the speech threshold rises to background + `noise_margin_db` (10 dB, capped at -20 dBFS);
  background = 10th percentile of the last 30 s. Speech must be loud for `speech_start_frames` (3 x 80 ms)
  in a row, so a click or a late beep does not start a recording. The beep is played with sounddevice
  and waited for (`winsound.Beep` returned early and the beep was recorded).
- Language: starts in `[voice] language`; "Evi, speak French" / "parle anglais" / "Türkçe konuş" switches
  (until changed or EVI restarts). Each language has its own Whisper hint, reply language and voice.

## Known limitations

- Speech recognition errors are the main quality problem ("capital" heard as "copypill", "captain"). A
  comparison tool exists (`stt_compare`); GPU Whisper needs cuBLAS for CUDA 12 and cuDNN 9, and the pip route
  for those is Linux only, so Windows setup is fiddly. Check current install steps before suggesting it.
- Religious-content rule: keyword detection only. A religious question without any listed word reaches the
  model (the answer check and the prompt line are the backstops). Turkish "camı" (the glass) is caught as
  "cami" (mosque) because accents are removed; French "jeûne" and "péché" cannot be listed for the same
  reason. No verified entries yet (`config/religion/*.toml` are empty on purpose). No scripture texts
  downloaded by `core.scripture_import`. Search is by words, so a question worded differently from the
  translation may find nothing (EVI then says it does not know). HadeethEnc is a selection of hadiths, not
  the full books. The local model sometimes picks a loosely related passage ("intentions" got a verse where
  God "intends" ease); not yet measured on the full library.
- Blocked-word list is crude and fails closed. Whisper misspellings one letter off are caught for
  blocked words of 5+ letters; shorter ones ("sil" as "sül") and two-letter mistakes still slip past. `system_stats` has no argument to cross-check.
- A sentence with a blocked word always gets the fixed reply, even a harmless question ("how do I delete a
  file?").
- Speaker verification is measured on the owner and one real guest only (threshold 0.53 sits
  between the owner's lowest 0.58 and the guest's highest 0.48): more guests needed to trust it.
  A recording of the owner played back is not tested. Typed text in the bar is never voice-checked.
  `close_app` is the only MEDIUM tool connected; no HIGH tool yet, so the PIN guards little.
  Without the bar a PIN cannot be typed. French/Turkish wording of the new replies not yet reviewed.
- Replies are not streamed (owner chose voice pipelining, 2026-12-21: the checked reply is voiced
  sentence by sentence, the next one while the current one plays; `voice.tts.speak_in_sentences`).
- A slow first model load (over 120 s after the laptop starts) no longer switches the model off; a
  missing Ollama still does.
- Prayer times: location goes online only when the owner says "find my location online" (ipapi.co)
  or "check prayer times online" (Aladhan, rounded position). Windows' automatic time zone is off on
  the owner's laptop: abroad, reminders come at the right moment but times are said in Turkey's
  clock. No Ramadan Isha change for Umm al-Qura. Not tried by voice yet.
- Files: not tried by voice yet. Summaries read at most the first 8,000 characters (local model
  context). Scanned PDFs (no text layer) are not read yet. A summary that mentions a religious
  word (e.g. the roadmap's "prayer times") is replaced by "I do not know" (fail closed). In
  French and Turkish the Downloads folder is called "downloads" (téléchargements / indirilenler
  are blocked words). Name search looks at names only, newest first, about 1 to 3 s;
  content search uses Windows' index, so a file Windows has not indexed yet (just saved, or a
  folder taken out of indexing) is not found, and scanned PDFs are not searchable.
- Workflows not tried by voice yet; attachments not tried on the real Outlook. Steps that
  already ran are not undone when a later step fails. Whisper may write "then" as "than" or
  drop it; the sentence then runs as one command as before.
- Screen reading not tried by voice yet. OCR reads pictures of text only (not images'
  meaning); small or coloured text may be misread; numbers can be split ("15" as "1 5").
  A summary may go to Claude when the owner said "go online", as file summaries do.
- Office and mail not tried by voice yet. Mail drafts not tried on the real Outlook (only
  reading was: 0 appointments, 2 unread, 9.6 s when Outlook must start). A draft's subject is
  the first words of the body unless said ("about ..."). Adding text with a blocked word
  ("moved", "copy") is refused. New Outlook (the web-based one) has no COM: classic Outlook only.
- Group 2 not tried by voice yet. Brightness read 0 on this laptop (maybe an external screen):
  not changed in testing. Do Not Disturb and Wi-Fi left out (no safe Windows call without admin).
  "gmail" is listed in near_ok (one letter from "email"); Turkish "parlak*" (brightness) in
  near_ok (close to "parola"). Web searches send the owner's words to Google/YouTube/Wikipedia.
- Notes and lists: not tried by voice yet. "write", "remove", "copy", "move", "rename", "send",
  "mail" are blocked words, so they cannot be used as verbs ("add", "note", "tick", "create"
  instead), and a note containing one is refused. Turkish list items keep their case ending
  ("sütü"). Documents get text added only at the end; Excel and PowerPoint are created but not
  filled by voice yet.
- Routines: not tried by voice yet. `media play_pause` is a toggle (Windows has no pause-only
  key), so a routine may start music. `say` sentences are not translated. A timed routine is
  skipped if the laptop was asleep (no catch-up). No close, typing or buttons in routines.
- Reminders: repeats only daily, weekdays or one weekday at a fixed time (not "every 2 hours",
  not monthly); snooze only the last one that rang; a sentence with a blocked word is
  never a reminder ("remind me to send ..."). They are not written to the hub's audit log (they run
  no tool). A reminder due during a conversation waits until it ends. Not tried by voice yet.
- Hub is one PC. No device agents yet. The online brain was tried once with a real key
  (2026-12-22): one answer, Claude Haiku 5.5 in 2.9 s (local model 1.3 s for the same
  question), $0.0003. The key must be in the window that runs EVI (Claude-app Terminal tabs
  started before the key was saved do not have it).

## Multilingual plan (approved by the owner: English, French, Turkish; Arabic set aside for later)

1. Measure (in progress): `stt_compare --languages ... [--detect]` per language and model. The language-model
   check in other languages waits for step 2 (today's safety check needs the English app name in the request).
2. **Done (English):** language packs `config/languages/<code>.toml` (command words, goodbye phrases, blocked
   words, fixed replies, prompt language name). English moved there with no behaviour change: old tests
   untouched, blocked list proven equal to the old pattern, model prompt byte-identical. Piper voice per
   pack: step 4.
3. **Reviewed by the owner (2026-12-21), tools on:** `fr.toml` and `tr.toml` (Arabic later), approved as
   drafted; `tools_allowed = true`. A new pack starts with `tools_allowed = false` until reviewed. Code changes:
   `core.language.fold()`/`words()` compare everything lower-case without accents (ş = s, ı = i, é = e);
   `[names]` gives apps and folders per-language names (the first is what EVI says); `blocked_prefixes`
   block every suffix of a verb (Turkish `sil`, French `supprim`); `verb_last = true` for Turkish (verb after
   the object, clauses walked from the end); `hint_item` orders the Whisper hint. A test guarantees no command
   word or name is itself blocked. `tests/test_multilingual.py` covers routing, goodbyes, safety and replies.
4. **Spoken switch command** (owner approved 2026-12-14, because auto-detect failed, see "Measured state"):
   "Evi, speak French" / "parle anglais" / "Türkçe konuş". The language stays until changed; the starting
   language comes from `evi.toml`. Whisper is always told the language. EVI replies in the current language
   with that language's Piper voice.
   **Built (2026-12-14), tried once with the microphone:** `[switch]` in each pack has `verbs` and, per
   target code, language names. `core.language.find_switch()` (every pack checked; at most 6 words): a name
   at the start of a word plus a verb anywhere, even split by Whisper ("par le turc"), or a name alone in at
   most 3 words. Exact phrases failed in the first test because Whisper mangles the verb but keeps the name.
   Verbs and names from every pack are mixed; `[switch.whole]` (en: "france", "turk") are how
   English Whisper writes French phrases, whole words and only with a verb. The tr pack has the same for Turkish Whisper
   ("Parle França", "Parla Angle"). Say the switch in the
   current language for best results ("speak French" while in English).
   `handle_text(..., languages=packs)` checks it first and returns `switch_to`; the assistant then changes
   Whisper's language and hint, `brain.lang` and the voice before speaking the `switched` reply. `tts_voice`
   per pack (English keeps `[voice] tts_voice`); a missing voice falls back to the default with a message.
   Voices (owner listened): `fr_FR-tom-medium` (Gilles drops nasal sounds), `tr_TR-dfki-medium` (Piper's
   only Turkish voice). `tests/test_switch.py` holds the real transcripts.

## Next steps (in rough order; full milestone list with ticks in `docs/ROADMAP.md`)

1. Done (2026-12-14 to 12-21): pre-roll fix, French and Turkish packs reviewed (tools on), switch command
   and voices, near-miss safety check, religious-content rule in code. Owner to choose trusted sources and
   add verified entries when wanted.
   Speech model stays `small` (measured); revisit the GPU only if more recordings show a bigger model helps
   (VRAM budget: 3.1 GB language model plus about 1.5 GB for large-v3-turbo int8 fits in 6 GB).
2. Emergency stop and PIN; spoken confirmation for MEDIUM-risk actions.
3. Prayer-time reminders (Phase 8).
4. Stream spoken replies; speaker verification.
5. Device agents and Android (Phase 6); a way to move the hub off the PC.
