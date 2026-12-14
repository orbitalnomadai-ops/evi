# EVI project log

What changed and why, newest first. One entry per working session.
Numbers measured on the owner's laptop live in `CLAUDE.md` ("Measured state"); milestones in `docs/ROADMAP.md`.
Entries before 2026-12-14 were rebuilt from the git history.

## 2026-12-14: Speech model choice, French and Turkish packs

**Measured (speech-to-text, the owner's 22 recordings: 10 English, 6 French, 6 Turkish).**

| Model | Hints | English | French | Turkish | Time per sentence (CPU) |
|---|---|---|---|---|---|
| `small` | yes | 7.1% | 9.7% | 20.0% | 2.3 s |
| `small` | no | – | 6.5% | 30.0% | 2.2 s |
| `large-v3-turbo` | yes | 5.4% | 16.1% | 35.0% | 9.9 s |
| `large-v3-turbo` | no | – | 6.5% | 30.0% | 9.5 s |

- **Decision: keep `small` for all three languages.** The bigger model was not better in French or Turkish,
  invented a sentence ("Merci d'avoir regardé cette vidéo !") and is 4x slower. The GPU speech-model step
  is not needed for now.
- The Turkish hint helps (30% to 20%). The French hint may hurt slightly; with 6 sentences one word moves
  the score 3 to 5 points, so it stays until more recordings say otherwise.
- Turkish is the weakest language: "Bilgisayarım" heard as "Bilgisayar'in", "makinesini" as "makinesi".
  The router's fuzzy matching still finds the right app in both cases.

**Commits.**
- `e522b06` French and Turkish language packs (drafts, `tools_allowed = false`) and multilingual matching:
  accent-free comparison, per-language app and folder names, blocked verb prefixes, Turkish verb-last order.
  `qwen3.5:4b` measured at French 52/54 and Turkish 54/54 with the same 18 requests.
- `6a4b6c3` English moved into a language pack (`config/languages/en.toml`) with no behaviour change;
  speech-to-text comparison tool got French and Turkish sentences and a `--detect` mode.

**Decisions by the owner.**
- Languages: English, French, Turkish now; Arabic set aside (its sentences stay in `stt_compare.py`).
- Language switching by a spoken command ("Evi, parle français"), because automatic detection failed:
  only 5/10 (`small`) and 6/10 (`large-v3-turbo`) of the owner's English sentences were recognised as English.
- Suggested order agreed: commit, project log, dropped-first-word fix, owner reviews the packs, step 4
  (switch command and voices), religious-content rule in code, then the rest of the roadmap.

**Open.**
- Owner reviews `fr.toml` and `tr.toml`, then sets `tools_allowed = true`.
- First word sometimes dropped ("Open", "Thanks"). Cause: the recorder starts at the first frame above
  -35 dB and kept only 0.32 s before it; recording 08 begins at -41 dB, i.e. already mid-word. Fix made:
  `PRE_ROLL_FRAMES` 4 to 10 (0.8 s) in `voice/listen.py`. Old English clips kept in
  `data/stt_samples/before_preroll_fix/`. **Verified** with 10 new English recordings: every clip now starts
  in silence (before: clip 08 at -41 dB, mid-word); "Open notepad and the calculator..." is complete again;
  `small` 8.9% word errors (7.1% before; the difference is "short joke" heard as "issue a joke", noise for
  10 sentences). "Thanks" became "Now": that clip's speech began 0.24 s after the microphone opened, so the
  owner started speaking as Enter was pressed. A quirk of the recording tool only; the assistant beeps when
  the microphone is ready.
- `EVI wake word 60-minute false-trigger result.pdf` is untracked: decide git or `data/`.

## 2026-11-23: Language-model brain and conversation mode

- `4704d9e` Safety checks: a proposed app or folder must be in what the owner said; destructive requests run
  no tool; the model stays loaded.
- `348530b` Brain connected to the voice assistant; the keyword router stays the fast path.
- `e0e4c0e`, `58ffa2d` Conversation mode (follow-up window, goodbye phrases, memory reset); blocked words
  matched as whole words; general chat allowed in the prompt.

## 2026-11-22: Voice

- `d4ffe6c` Microphone check tool. `8cee038` Live wake-word test (openWakeWord).
- `ad267b5` Speech-to-text with silence detection. `f1cb5bd` Wake word, speech-to-text and routing connected to the hub.
- `18ee261` Multi-command sentences, English and French commands; then `ad1e082` back to English only
  (French returned on 2026-12-14 as a language pack).
- `a770a7c` Spoken replies with Piper. `0a51533`, `e114b36` Config cleanup, chosen voice, config test.
- `d75478b` Custom wake-word models and the measuring tool. `3f4fadb` Trained "Evi" wake word, threshold 0.7.

## 2026-11-21: Hub and security

- `df71b11` Project structure. `7a5c16d` Hub with token authentication.
- `10125c3` Permission gate and append-only audit log. `08c3cba` `open_app`, `list_folder`, `system_stats` behind the gate.
