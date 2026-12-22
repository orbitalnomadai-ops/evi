# EVI roadmap

Milestones in rough order. Tick a box when a milestone is finished and tested on the owner's laptop.
Sizes are rough: S = a session or two, M = several sessions, L = a phase of its own.
Details and measured numbers live in `CLAUDE.md`.

Last updated: 2026-12-21. Done 7, in progress 5, remaining 6.

## Done

- [x] 1. **Hub and security**: bearer token, risk tiers, append-only audit log, safe tools
      (`open_app`, `list_folder`, `system_stats`).
- [x] 2. **Voice (Phase 3)**: microphone, speech-to-text (faster-whisper `small`), Piper voice,
      custom "Evi" wake word (`wake_threshold = 0.7`).
- [x] 3. **Language model brain (Phase 4)**: `qwen3.5:4b` proposes actions; safety checks validate them (90/90).
- [x] 4. **Conversation mode**: follow-ups without the wake word, goodbye phrases, memory cleared at the end.
- [x] 5. **Measuring tools**: `wake_eval`, `llm_eval`, `stt_compare`.
- [x] 6. **Multilingual step 1: measure** (S). Record French and Turkish samples; compare `small`, `medium`,
      `large-v3-turbo` with and without language detection; choose a speech model and how EVI picks the language.
      Done so far: auto-detect measured and rejected (6/10 even with `large-v3-turbo`); owner chose a spoken
      switch command (2026-12-14). French and Turkish recorded; `small` chosen for all three languages
      (Turkish 20% word errors, the weakest). Measuring step complete.
- [x] 7. **Multilingual steps 2 to 4** (M): language packs (`config/languages/<code>.toml`), French and
      Turkish packs reviewed by the owner (tools on, 2026-12-21), spoken switch command, one Piper voice per
      language. Tried with the microphone 2026-12-21: commands and switching work in all three languages.

## In progress

- [ ] 8. **Safety brakes** (built 2026-12-21, not yet tried with the microphone): emergency stop by voice,
      Ctrl+Alt+S or the bar's menu (survives a restart); spoken yes/no for MEDIUM actions; typed PIN for
      HIGH ones, three wrong PINs stop EVI for 5 minutes. Still to do: owner sets a PIN, tries it by voice
      and in the bar, reviews the French and Turkish wording. Needed before app control (next).

- [ ] 9. **Religious-content rule in code** (built 2026-12-21, not yet tried on the laptop):
      `[religion]` words per pack, questions never reach the model, verified entries only (`config/religion/`, empty until the owner adds some), the model's
      answers checked too. Measured with `core.religion_eval`: 44/44 religious samples caught, 41/43 normal
      sentences passed. Still to do: the owner chooses trusted sources and adds entries.
      Quoting engine built 2026-12-21 (Quran, Sahih al-Bukhari, Sahih Muslim only; quotes only), sources
      picked (QuranEnc, HadeethEnc) and imported. Still to do: measure with ~20 of the owner's questions.

- [ ] 14. **Online and hybrid mode** (L; brain part built 2026-12-21, first real answer 2026-12-22):
      Claude Haiku 5.5 through the Anthropic API when the internet works, the local model otherwise
      (`[llm] mode`), EVI says when it switches, a monthly spending limit and a spoken spending report.
      Owner's rule 2026-12-21: local by default; online for one conversation when asked, or after EVI
      asks "Shall I try online?" (built).
      Still to do: install `anthropic`, set the key, measure Haiku and Sonnet with `llm_eval`, microphone
      test. Floating bar, wider folder access, cloud voices: each needs its own design.
- [ ] 18. **Floating bar** (M; owner approved 2026-12-21): always-on-top pill with a light that shows
      listening, thinking, speaking and offline, the last heard and said lines, typing, a stop button,
      hotkey Ctrl+Alt+E. Built: the light's maths, the assistant's shared status, the hotkey, typed
      sentences. Glow test: tkinter 2.2% CPU, PySide6 0.8%; owner picked PySide6. Window built
      (`python -m voice.assistant --bar`). Added 2026-12-21: close to a tray icon, round when idle,
      optional always-on-top, live captions, tap the light to talk or stop, smooth opening.
      Still to do: microphone test on the laptop.
- [ ] 19. **App control** (L; owner asked 2026-12-21, three steps): 1. safety brakes (item 8);
      2. **local app control, built 2026-12-21**: switch to, minimise, maximise, restore and close
      (after a yes) the allowed apps, play/pause/next/previous, volume, and "type ..." into Notepad
      only; Windows' own functions (`core/desktop.py`), nothing installed, nothing online. Model check
      72/72 English, 69/72 French, 72/72 Turkish. Still to do: owner tries it with the microphone and
      picks more apps. **Buttons inside apps, built 2026-12-21:** "press 7 plus 3 equals", "click File
      in Notepad" (Calculator and Notepad only; never-press words and every blocked word refused;
      library `uiautomation`, measured against pywinauto). Still to do: microphone test, more apps.
      3. online "do it for me" (Claude computer use), with permission each time: later.
- [ ] 20. **Files: reading and writing** (L; owner approved 2026-12-22, ~55 abilities in steps).
      Step 1 built 2026-12-22: Desktop, Downloads, Pictures, Music, Videos added; find, open
      (documents and media only) and read (text and code; Word, PDF, Excel, PowerPoint once their
      packages are installed); summaries without tools. Step 2 built 2026-12-22: notes, lists
      (add, read, tick), new Word/Excel/PowerPoint/text documents, adding spoken text to a Word
      or text document, all in Documents/EVI. Step 3 built 2026-12-22: 14 more apps, websites
      and web searches, clipboard (read/summarise), lock screen, dark mode, brightness; a
      settings window and "how EVI works" answers. Step 4 built 2026-12-22 (pywin32): calendar,
      open Word document and Excel sheet, save as PDF, mail reading and drafts (owner unblocked
      "mail"/"email"; EVI never sends). Step 5 built 2026-12-22: search inside documents
      (Windows' search index); reading the screen (Windows' own OCR); workflows (known
      commands joined by "then", files attached to mail drafts). Model-planned app workflows
      set aside (cost).

## Remaining

- [ ] 10. **Prayer-time reminders (Phase 8)** (M): built 2026-12-21. Automatic location (Windows,
      last place, a named city, online only when asked), method by country, standard Asr, spoken
      reminders and questions in en/fr/tr; within 1 minute of Aladhan and Diyanet. Still to do:
      hear a reminder, ask by voice.
- [ ] 11. **General reminders and automation** (M): reminders and timers built 2026-12-21 (en/fr/tr,
      fixed rules, kept through restarts, missed ones said at start); repeating ones (daily,
      weekdays, a weekday) and snooze 2026-12-22; routines (phrase, time, menu) 2026-12-22.
      Still to do: try by voice.
- [ ] 12. **Faster spoken replies** (S): voice pipelining built 2026-12-21 (owner's choice over full
      streaming): a 57-word answer starts speaking after 0.11 s instead of 0.64 s. Still to do: hear it.
- [ ] 13. **Speaker verification** (M): built 2026-12-21 for "yes" and "Evi, resume" (ResNet34,
      measured on the owner and one guest). Still to do: try by voice; more guests; a recording
      played back.
- [ ] 15. **Device agents and Android (Phase 6)** (L).
- [ ] 16. **Watch** (L).
- [ ] 17. **Move the hub off the PC** (L). Set aside 2026-12-21 by the owner: monthly cost.

## Set aside

- [ ] **Any language, online only** (owner, 2026-12-21): chat in any language when EVI uses Claude.
      Needs a way to keep religious questions and blocked words safe in languages without a reviewed
      pack. Later.
- [ ] **Arabic**: sentences already written in `voice/stt_compare.py`; add `"ar"` back to `LANGUAGES`
      and write its language pack when the owner decides.
