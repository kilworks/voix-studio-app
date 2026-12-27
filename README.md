# Voix Studio

A Windows desktop app that makes a voice say a typed text. It was made for game teams: import a table of lines, give a
voice to each character, listen, keep the best take, export the sounds. Everything runs on your own PC.

Voix Studio is a modified copy of [Voicebox](https://github.com/jamiepine/voicebox) 0.7.3 by Jamie Pine and the
Voicebox contributors. It is a separate project: do not report its problems to them.

![The game lines screen: a table of lines, a voice for each character](docs/game-lines.png)

![The screen that adds a voice asks for consent](docs/add-voice.png)

## What this copy adds

- A game lines screen: import a CSV or JSON table, redo only what changed, several takes for a line, zip export.
- An inaudible watermark and a "Synthetic voice" notice in every sound it makes.
- A consent box before any voice is copied or imported.
- Nothing is downloaded unless you ask for it. The interface is in English.

## Download and install

The installer is on the Releases page of this repository, with its licences and sources. It works on the processor of
any 64-bit Windows 10 or 11 PC. The file is not signed, so Windows may warn you: "More info", then "Run anyway".

The installer of the first public test version was built from this code. Only the licence and documentation texts differ.

The rest of this page is for people who want to read, change or run the source.

## What you need for the source

- Windows 10 or 11, and about 10 GB of free disk space.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.12 by itself, and
  [Bun](https://bun.sh) and [git](https://git-scm.com/downloads) (two libraries come straight from GitHub).
- ffmpeg: `winget install Gyan.FFmpeg`.
- An NVIDIA card is optional: about 5 seconds for a short sentence with an 8 GB card, 20 to 30 seconds without.

## Install from the source

In a terminal, in this folder (PowerShell or bash):

```
uv venv venv --python 3.12
uv pip install -p venv -r scripts/cpu-torch.txt --index-url https://download.pytorch.org/whl/cpu
uv pip install -p venv -r backend/requirements.txt pytest pytest-asyncio pyinstaller
uv pip install -p venv --no-deps -r backend/requirements-nodeps.txt
bun install
venv/Scripts/python scripts/check.py
```

The whole takes 5 to 10 minutes and about 3 GB, a small English language model included. The last command must end
with `RESULT: all good`. To use an NVIDIA card, replace the second line with
`uv pip install -p venv torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128`.

## Start it

Two terminals, both in this folder:

```
venv/Scripts/python -m uvicorn backend.main:app --port 17831
```

```
bun run dev:web
```

Open the address the second one prints (usually `http://localhost:5173`).

## First try

1. On the Models page (the box in the left bar), download Qwen 1.7B (3.5 GB), or the 0.6B one (1.2 GB) on a small card
   or without one.
2. On the Voices page (the microphone), press "New Voice", record or upload 10 to 30 seconds of **your own** speech
   without music, type the exact words you said, and tick the consent box.
3. Open Game lines, create a project, press "Table template", fill the file and import it:

   ```
   id;character;text;tone
   door_01;Guard;Halt, who goes there?;neutral
   ```

4. Choose the voice of each character, press "Generate what is missing", listen, then "Export zip".

A tone (calm, excited, angry, laughing) is not a setting: it is a second voice named `Name (angry)`, recorded in that
tone.

## Settings

Nothing has to be set. Models, limits, thresholds and tones are in one commented file, `backend/tuning.py`. When you
run it from the source, voices and sounds are stored in the `data` folder. `VOICEBOX_MODELS_DIR` moves the models.

## Ask Claude for a change

Install [Claude Code](https://claude.com/claude-code), open a terminal in this folder, run `claude`, and say what you
want in plain words. `CLAUDE.md` already tells it how the project works. For example:

- "Allow longer game lines, and run the check."
- "Add a column to the lines table that shows the number of characters."
- "Explain what happens between the Generate button and the sound."

Before the first change, keep a copy you can go back to (warnings about line endings are harmless):

```
git init
git add .
git commit -m "As downloaded"
```

## Limits

- English only. Made and tested on Windows; the Mac and Linux code comes from Voicebox and is not
  tested here.
- The installer does not include the engine for NVIDIA cards: it uses the processor. From the source, a card works.
- Sounds may not be found again if a folder above the app's data is itself named `data` (for example a Windows user
  called "data"). This is fixed in the next version.
- The likeness score is a help, not a proof. Listen.
- The watermark and the notice do not survive every conversion.

## Use it properly

Written consent, watermark, no impersonation: read [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md) before the first voice
that is not yours.

## Licence

[MIT](LICENSE), for the code of Voicebox and for the changes made here ([NOTICE.md](NOTICE.md) says which).

Copyright (c) 2026 StormRock for these changes.

MIT covers the source code of this repository, **not everything in an installer** built from it. The installer also
contains GPL-3.0 parts (pedalboard, espeak-ng, phonemizer, pykakasi, piper_phonemize), so the installer as a whole is
handed over under GPL-3.0, with the source of those parts. Read [legal/SOURCE_OFFER.md](legal/SOURCE_OFFER.md) before
giving one to anybody. Every library is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The models are not covered either. They are downloaded from their authors: Qwen3-TTS 1.7B and 0.6B are under
Apache-2.0. The licence of each other model is shown in the app before you download it.
