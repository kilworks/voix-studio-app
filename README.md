# Voix Studio

### [Download for Windows](https://github.com/kilworks/voix-studio-app/releases/download/v0.8.0/Voix.Studio_0.8.0_x64-setup.exe)

Version 0.8.0, 556 MB, free. Windows 10 or 11, 64-bit, no graphics card needed. Windows may warn you because the file is not signed: "More info", then "Run anyway".

A Windows desktop app that makes a voice say a typed text. It was made for game teams: import a table of lines, give a
voice to each character, listen, keep the best take, export the sounds. Everything runs on your own PC.

![The game lines screen: a table of lines, a voice for each character](docs/game-lines.png)

![The screen that adds a voice asks for consent](docs/add-voice.png)

![A voice from clips: the clips are added, one button makes the voice](docs/from-clips-start.png)

![The voice from clips is ready: listen, give it a name, save](docs/from-clips-ready.png)

- Copy a voice from 10 to 30 seconds of recording, with the consent of the person, or use one that is included.
  The installer brings 7 voices, shared with the agreement of the people: [VOICES.md](VOICES.md). This code holds none.
- Make a voice from several videos or sounds, with the consent of the person: "Voices", "From clips" takes away music and
  noise, keeps one person, writes the words, tries the voice and lets you listen before you save it. It downloads its
  helpers once (739 MB) and works without a graphics card.
- Every sound carries an inaudible watermark and a "Synthetic voice" notice.
- Nothing is downloaded unless you ask for it. The app and the voices are in English.

## Try it

The installer is on the [Releases](../../releases) page. It works on the processor of any 64-bit Windows 10 or 11 PC.
The file is not signed, so Windows may warn you: "More info", then "Run anyway".

1. The first start guides you: one download chosen for your PC (2.5 GB, or about 5.3 GB with what an NVIDIA card needs to
   go faster: you choose), one of the included voices, a sentence, the sound saved. "Show me again" in Settings, General opens it later.
2. Speak: "Add a voice", 10 to 30 seconds of **your own** speech, the exact words you said, the consent box.
   [docs/ADD_A_VOICE.md](docs/ADD_A_VOICE.md) shows it.
3. Game lines: create a project, take the "Table template", fill it, import it, choose the voices, generate, export.

## Change it

You need Windows and [git](https://git-scm.com/downloads). No graphics card, no voice model.

```
git clone https://github.com/kilworks/voix-studio-app
cd voix-studio-app
.\dev
```

The app opens at the address it prints, with stand-in engines: a hum instead of a voice, everything else is real.
[CONTRIBUTING.md](CONTRIBUTING.md) goes from there to a proposal, [ARCHITECTURE.md](ARCHITECTURE.md) says where to
change what, and [docs/FIRST_TASKS.md](docs/FIRST_TASKS.md) lists real things to start with. With
[Claude Code](https://claude.com/claude-code) or another assistant, open this folder and say what you want in plain
words. An assistant can also add voices with you: "Read docs/FOR_AI_ASSISTANTS.md, then help me add a voice".

## Something does not work

"Debug with AI", next to the error or in Settings, General, shows a report of what broke on your PC, without your texts or
the names of your voices. One click opens Claude or ChatGPT, where you paste it, or hands it to Claude Code if you have it.
Nothing is sent before you do it. This project has no personal support: your assistant is the one that helps. The guide the assistant follows is [docs/DEBUG_WITH_AI.md](docs/DEBUG_WITH_AI.md).

## Limits

- English only. Made and tested on Windows. The Mac and Linux code comes from Voicebox and is not tested here.
- On our test PC, a short sentence took about 10 seconds with an NVIDIA card (RTX 3070 Ti), 17 to 24 seconds without. Yours will differ.
- The likeness score is a help, not a proof. Listen.
- The watermark and the notice do not survive every conversion.

## Use it properly

Written consent, watermark, no impersonation: read [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md) before the first voice
that is not yours.

## Licence

[MIT](LICENSE). Voix Studio is a modified copy of [Voicebox](https://github.com/jamiepine/voicebox) 0.7.3 by Jamie Pine
and the Voicebox contributors, a separate project: do not report its problems to them. [NOTICE.md](NOTICE.md) says what
was changed.

Copyright (c) 2026 StormRock for these changes.

MIT covers this source code, **not everything in an installer**. It also contains GPL-3.0 parts (pedalboard, espeak-ng,
phonemizer, pykakasi, piper_phonemize), so an installer as a whole is handed over under GPL-3.0, with the source of those
parts: read [legal/SOURCE_OFFER.md](legal/SOURCE_OFFER.md) before you give one to anybody. Every library is in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The models come from their authors, each under its own licence, shown
in the app before the download.
