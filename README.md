# Voix Studio

## [Download for Windows](https://github.com/kilworks/voix-studio-app/releases/download/v0.8.0/Voix.Studio_0.8.0_x64-setup.exe)

Version 0.8.0, 556 MB, free. For Windows 10 or 11 (64-bit). Plan for 16 GB of memory and 6 GB of free disk space. You
don't need a graphics card.

Windows may warn you because the file is not signed: click "More info", then "Run anyway".

## What it does

You type a line in English, pick a voice and get the sound. It all happens on your own PC.

7 voices are included, given with the agreement of the people ([the list](VOICES.md)). You can add your own voice, or
the voice of someone who said yes, with 10 to 30 seconds of recording.

![The Speak screen: the voices on the left, the line to say in the middle, example lines on the right](docs/speak.png)

## Get started

1. Run the installer and open Voix Studio.
2. Accept the download it suggests for your PC (2.5 GB, or about 5.3 GB with what an NVIDIA card needs to go faster). It
   is done once. Then choose a voice.
3. Type your line, press "Generate", listen, and press "Download" to keep the sound.

## Add a voice

Press "Add a voice", record or choose a file, write the words you hear in it, and tick the box that says the person
agreed. [This page](docs/ADD_A_VOICE.md) shows each step.

![Adding a voice: the recording, the words said in it, the name and the consent box](docs/add-voice.png)

If you only have videos or longer recordings, open "Voices", then "From clips". The app takes out the music, the noise and
the other people, writes the words, and lets you listen before you save the voice. It needs one more download, 739 MB.

![From clips: the files are added and the voice is ready to be made](docs/from-clips-start.png)

![From clips: the voice is ready, with a sentence to listen to](docs/from-clips-ready.png)

## Voice a whole game

"Game lines" takes a table with all your lines. Press "Download a blank table", fill it, import it and give a voice to
each character. The app makes all the sounds, you redo the ones you don't like, then download them together.

![Game lines: a voice for each character, and the lines ready to play](docs/game-lines.png)

## If something breaks

Press "Debug with AI", next to the error or in Settings, General. It writes a report without your texts or the names of
your voices, for you to paste into Claude, ChatGPT or another assistant. Nothing is sent before you do it. The assistant
can follow [this guide](docs/DEBUG_WITH_AI.md).

There is no personal support for this project. For a security problem, see [SECURITY.md](SECURITY.md). If your voice is
used here without your agreement, [VOICES.md](VOICES.md) says how to have it removed.

## Limits

- English only.
- On our test PC, a short sentence took about 10 seconds with an NVIDIA card (RTX 3070 Ti) and 17 to 24 seconds without.
  AMD and Intel cards are not used. [What your PC needs](docs/REQUIREMENTS.md) has the details.
- It was tested on one Windows 11 PC. The Mac and Linux code comes from Voicebox and was not tested.
- The likeness score can be wrong, so listen before you use a sound.

## Use it properly

Copy a voice only if it is yours or if the person agreed, in writing. Say that the voice is synthetic, and never use it
to pass for someone. [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md) has the full rules and an example of agreement.

Every sound carries an inaudible watermark and a "Synthetic voice" notice in the file. Some conversions remove them.

## Change the app

You need Windows and [git](https://git-scm.com/downloads), but no graphics card and no voice model.

```
git clone https://github.com/kilworks/voix-studio-app
cd voix-studio-app
.\dev
```

The app opens at the address it prints. The voices are replaced by a hum, the rest works as usual.
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to propose a change, [ARCHITECTURE.md](ARCHITECTURE.md) where things are,
and [docs/FIRST_TASKS.md](docs/FIRST_TASKS.md) lists tasks to start with. AI assistants have
[their own guide](docs/FOR_AI_ASSISTANTS.md).

## Licence

The code is under the [MIT licence](LICENSE). Voix Studio is a modified copy of
[Voicebox](https://github.com/jamiepine/voicebox) 0.7.3, a separate project: please don't report our problems to them.
[NOTICE.md](NOTICE.md) lists what we changed.

Copyright (c) 2026 StormRock for these changes.

The installer also contains GPL-3.0 parts (pedalboard, espeak-ng, phonemizer, pykakasi, piper_phonemize), so as a whole it
is under GPL-3.0. The source of those parts is next to it on the [release page](../../releases). Before you give a copy to
anybody, read [legal/SOURCE_OFFER.md](legal/SOURCE_OFFER.md): it says what must go with it. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists every library. Each voice model has its
own licence, shown in the app before the download.
