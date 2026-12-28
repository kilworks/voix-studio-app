# First tasks

Real defects and limits, each seen in the code. Smallest first. Say in an issue that you take one.

1. **Old name in messages.** Some texts a person can read still say "Voicebox" for this app: the title "Voicebox
   Dictate" and the permission messages in `tauri/src-tauri/src/main.rs`, the title of the `/docs` page of the server
   (`backend/app.py`). Done when they say Voix Studio. Leave internal names, the notices and the credits as they are.
2. **A comment that lies.** `backend/tuning.py` sends the reader to `locales/{fr,en}`: there is no French any more.
3. **An error that says nothing.** A file that is not a sound, renamed to .wav and added to a voice, answers "Invalid
   reference audio: Error validating audio: " with nothing behind (`backend/utils/audio.py`). Done when it says that the
   file cannot be read as a sound, with a test.
4. **Stories, a deleted voice.** A story line whose voice was deleted answers "Profile not found". Done when it says to
   choose a voice first, like the other screens (`backend/utils/problems.py`), with a test.
5. **The length of a game line is written in five places.** `MAX_TEXT` in `backend/tuning.py`, twice 500 in
   `backend/routes/game_lines.py`, twice in `app/src/components/GameLines/GameLinesTab.tsx`, and the message `bad_text`.
   Done when changing `MAX_TEXT` is enough.
6. **A download that never ends.** Asking the server to download a model already in memory leaves it "downloading" for
   ever (`track_model_download`, `backend/backends/__init__.py`). The screen does not offer it, the API does.
7. **Two requests, one download.** When two requests wait for the same download and one is cancelled, the model shows as
   not downloaded until the download starts. Same function.
8. **A failed new take hides the first one.** When a new take fails, the whole sound is marked failed, and Retry writes
   over the file of the first take (`_save_generate`, `backend/services/generation.py`). Done when the first take stays
   and can be played.
9. **`dev` on Linux and Mac.** `scripts/dev.py` is only tried on Windows. On Linux it downloads the graphics card
    version of PyTorch, several gigabytes for nothing. Done when it takes the processor version, tried on both.
