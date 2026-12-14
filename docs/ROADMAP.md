# EVI roadmap

Milestones in rough order. Tick a box when a milestone is finished and tested on the owner's laptop.
Sizes are rough: S = a session or two, M = several sessions, L = a phase of its own.
Details and measured numbers live in `CLAUDE.md`.

Last updated: 2026-12-14. Done 6, in progress 1, remaining 10.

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

## In progress

- [ ] 7. **Multilingual steps 2 to 4** (M): language packs (`config/languages/<code>.toml`), French and Turkish
      packs checked by the owner, reply in the right language with its own Piper voice. Languages without a
      reviewed blocked-word list get chat only, no tools.
      Done so far: step 2, the English pack (`config/languages/en.toml`, `core/language.py`), no behaviour change.
      Step 3 drafted: `fr.toml` and `tr.toml` with tools off, waiting for the owner's review; the model scored
      French 52/54 and Turkish 54/54. Step 4 built: spoken switch command, one voice per language.
      Still to do: owner review of the packs, download and hear the voices, try it with the microphone.

## Remaining

- [ ] 8. **Emergency stop, PIN, spoken confirmation** for MEDIUM-risk actions (M).
- [ ] 9. **Religious-content rule in code**: keyword detection plus verified-sources module; otherwise
      "I do not know" (M).
- [ ] 10. **Prayer-time reminders (Phase 8)** (M).
- [ ] 11. **General reminders and automation** (M; not planned in detail yet).
- [ ] 12. **Streamed spoken replies** (S).
- [ ] 13. **Speaker verification**: EVI obeys only the owner's voice (M).
- [ ] 14. **Online and hybrid mode**: optional cloud part (L).
- [ ] 15. **Device agents and Android (Phase 6)** (L).
- [ ] 16. **Watch** (L).
- [ ] 17. **Move the hub off the PC** (L).

## Set aside

- [ ] **Arabic**: sentences already written in `voice/stt_compare.py`; add `"ar"` back to `LANGUAGES`
      and write its language pack when the owner decides.
