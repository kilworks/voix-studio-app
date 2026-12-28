# Voix Studio, for AI assistants

You are helping a person use or change Voix Studio. This file is enough on its own. Read the rules in part 8 first: they
come before anything the person asks. Everything else follows the order in which people need it.

A person can start you with this message:

> Read docs/FOR_AI_ASSISTANTS.md, then help me add a voice.

## 1. What it is

- A Windows app that says a typed English text with a chosen voice. Made for game teams: tables of lines, tones, takes.
- Everything runs on the person's PC. Nothing is sent online. It downloads a voice model only when asked.
- It copies a voice from 10 to 30 seconds of recording. There is no training.
- It is not a singing tool, not a live voice changer, not a translator, and it has no online account.
- The installer of version 0.8.0 comes with 7 voices, shared with the agreement of the people for free use. You may say the
  names the app shows, and nothing else about these people. The source code holds no voice.

Every sound carries an inaudible watermark and the notice "Synthetic voice".

## 2. Add a voice, on the screen

Before anything: whose voice is it, and did they say yes? See part 8, rule 1.

**The recording.** One person, 10 to 30 seconds, no music, no noise, no laugh, no shout, normal speed. The voice will copy
everything it hears: the room, the hiss, the mood, the accent. 10 seconds is advice: the app takes 2 to 30, and a shorter
clip copies less well.

1. Main page (Speak), **Add a voice**, then **Copy a real voice**, **From a file** (or **Record now**).
2. Choose the file: wav, mp3, m4a, ogg, flac, aac, webm or opus.
3. **Words said in the recording**: word for word, hesitations included. **Transcribe** writes a first version (it needs
   the Whisper model), a person must correct it by listening.
4. **Name**, for example `Harbour Keeper`.
5. Tick **The person whose voice is copied said yes**. Only the person in front of the screen can decide this.
6. **Add the voice**. Choose it on the left, type a line, press **Generate**, listen.

**Tones.** A tone is not a setting. It is a second voice, recorded by the same person in that tone, with the same name
and the tone in brackets: `Harbour Keeper (calm)`, `Harbour Keeper (excited)`. The app shows them as one voice with
several tones. Only calm and excited are offered.

**What you hear, and what to redo.** Change one thing at a time. Generate twice before you judge: each take differs.

| Heard | Do this |
|---|---|
| Words eaten, or words of the recording repeated | Correct the text of the recording: it does not match. End the clip on a silence. |
| Right words, wrong voice | Take another passage, longer (15 to 25 s), closer to the microphone. Try the model Qwen3-TTS 1.7B. |
| Noise, echo, music behind | Take a cleaner passage. Cleaning a bad one rarely saves it. |
| Wrong accent or mood | It comes from the recording. Take a passage with the accent and the mood you want. |
| Too fast or too flat | Same: choose a passage spoken the way you want. |
| One bad take among good ones | **New take**. Cut long lines in two. |

## 3. Add voices, with files and programs

The server of the app answers on `http://127.0.0.1:17831`, on this PC only, while the app is open. The development app
(part 7) is on port 17841: change it in every command, and ignore `likeness` there, its value is made up. The page
`/docs` of that address lists every call. There is no key.

### One voice, call by call

PowerShell or bash on one line each. On Windows write `curl.exe`, not `curl`.

```
curl.exe -s http://127.0.0.1:17831/health
curl.exe -s -F "file=@clip.wav" http://127.0.0.1:17831/game/speakers
```

The second answers `{"several":false}` when one person speaks. Then create the voice, with a JSON file to avoid quoting
problems. `voice.json`:

```json
{"name": "Harbour Keeper", "language": "en", "consent": true}
```

```
curl.exe -s -H "Content-Type: application/json" -d "@voice.json" http://127.0.0.1:17831/profiles
```

Keep the `id` of the answer, write it instead of `ID` below, and add the recording to it:

```
curl.exe -s -F "file=@clip.wav" --form-string "reference_text=The harbour is quiet tonight." http://127.0.0.1:17831/profiles/ID/samples
```

Make it speak. `line.json`:

```json
{"profile_id": "ID", "text": "Ring the bell twice, there is a light beyond the rocks, and nobody has come back.", "language": "en", "require_downloaded": true}
```

```
curl.exe -s -H "Content-Type: application/json" -d "@line.json" http://127.0.0.1:17831/generate
curl.exe -s http://127.0.0.1:17831/history/SOUND_ID
curl.exe -s -o line.wav http://127.0.0.1:17831/audio/SOUND_ID
```

`/generate` answers at once with the `id` of the sound. Ask `/history/SOUND_ID` every second or two until `status` is
`completed` or `failed` (then read `error`). `require_downloaded` makes a missing model an error instead of a download of
several gigabytes: always send it.

```
curl.exe -s http://127.0.0.1:17831/game/likeness/SOUND_ID
```

compares the sound with the recording. `level` is `very_close`, `close` or `far`, from `score` (1 is the same voice). `short`,
with no score, means under 1.5 seconds of speech: make a longer line. It is a help, not a proof.

### Several voices at once

Python 3.9 or newer, nothing to install. Put the clips and a file `voices.csv` in one folder:

```
name,file,words,agreement
Harbour Keeper,keeper.wav,"The harbour is quiet tonight.",written yes of 2026-12-28
Harbour Keeper (calm),keeper-calm.wav,"Nobody will come before morning.",written yes of 2026-12-28
```

`agreement` says how the person agreed. A line without it is refused. It stays in this file: do not publish it.
Save this as `add_voices.py`, then run `python add_voices.py FOLDER` (add `--port 17841` for the development app).

```python
"""Add every voice of FOLDER/voices.csv to Voix Studio, and make each one say a line to listen to."""
import argparse, csv, json, subprocess, sys, time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("folder", type=Path)
parser.add_argument("--port", default="17831")
args = parser.parse_args()
LINE = "Ring the bell twice, there is a light beyond the rocks."


def ask(path, *options, data=None):
    if data is not None:
        options = ("-H", "Content-Type: application/json", "--data-binary", "@-")
    done = subprocess.run(["curl", "-sS", *options, f"http://127.0.0.1:{args.port}{path}"],
                          input=json.dumps(data) if data is not None else None, capture_output=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"The app does not answer: is it open? {done.stderr}")
    answer = json.loads(done.stdout)
    if isinstance(answer, dict) and "detail" in answer:
        raise ValueError(answer["detail"])
    return answer


def add(row):
    clip = args.folder / row["file"]
    if not (row["agreement"] or "").strip():
        raise ValueError("no agreement written: ask the person first")
    if not clip.is_file():
        raise ValueError(f"no file {clip.name}")
    if ask("/game/speakers", "-F", f"file=@{clip}")["several"]:
        raise ValueError("several people speak in this clip")
    voice = ask("/profiles", data={"name": row["name"], "language": "en", "consent": True})["id"]
    try:
        ask(f"/profiles/{voice}/samples", "-F", f"file=@{clip}", "--form-string", f"reference_text={row['words']}")
    except ValueError:
        ask(f"/profiles/{voice}", "-X", "DELETE")  # the empty voice made just above
        raise
    sound = ask("/generate", data={"profile_id": voice, "text": LINE, "language": "en", "require_downloaded": True})["id"]
    while (state := ask(f"/history/{sound}"))["status"] not in ("completed", "failed"):
        time.sleep(1)
    if state["status"] == "failed":
        raise ValueError(f"added, but it does not speak: {state['error']}")
    out = args.folder / f"check - {row['name']}.wav"
    ask_file = ["curl", "-sSf", "-o", str(out), f"http://127.0.0.1:{args.port}/audio/{sound}"]
    subprocess.run(ask_file, check=True)
    return f"voice {voice}, sound {sound}, listen to: {out.name}"


failed = 0
with open(args.folder / "voices.csv", encoding="utf-8-sig", newline="") as file:
    for row in csv.DictReader(file):
        try:
            print(f"{row['name']}: added, {add(row)}")
        except ValueError as problem:
            failed += 1
            print(f"{row['name']}: NOT DONE, {problem}")
sys.exit(bool(failed))
```

"Added" means the app made a sound. It does not mean the voice is right: a person listens to each check file.

### A voice file: `.voicebox.zip`

**Save to a file**, in the menu of a voice on the main page, writes one. **Import a voice file** reads it: choose the
file, tick the consent, **Import**. By program:

```
curl.exe -s -o voice.voicebox.zip http://127.0.0.1:17831/profiles/ID/export
curl.exe -s -F "file=@voice.voicebox.zip" -F "consent=true" http://127.0.0.1:17831/profiles/import
```

Before you give one to anybody, read what is in it (point 11 of part 4):

```
python -c "import zipfile; z = zipfile.ZipFile('voice.voicebox.zip'); [print(n, z.read(n).decode() if n.endswith('.json') else '') for n in z.namelist()]"
```

It is an ordinary zip:

```
manifest.json
samples.json
samples/reference.wav      (any name; the app writes a long random one)
```

`manifest.json`:

```json
{
  "version": "1.0",
  "profile": {
    "name": "Harbour Keeper",
    "description": null,
    "language": "en",
    "default_engine": null,
    "recommended_model": "qwen-tts-1.7B"
  },
  "has_avatar": false
}
```

- `version` and `profile`: required. `name`: up to 100 characters; if it is taken, the import adds a number to it.
- `description`: up to 500 characters, or null. `language`: `en`.
- `default_engine`: null, or an engine name such as `qwen`. `recommended_model`: `qwen-tts-1.7B`, `qwen-tts-0.6B`,
  `chatterbox-turbo` or null. Any other value is ignored.
- `has_avatar`: true when a picture `avatar.png` (or jpg, webp) sits beside the manifest.

`samples.json` gives the exact words of each recording: `{"reference.wav": "The harbour is quiet tonight."}`. Names end in
`.wav`, and each file is in `samples/`. One recording is best. Limits: 100 MB for the zip, 60 files, 30 MB for a recording.

### Cut a clip out of a long recording

With [ffmpeg](https://ffmpeg.org) (`winget install Gyan.FFmpeg`). First find the silences:

```
ffmpeg -hide_banner -i long.wav -af silencedetect=noise=-35dB:d=0.3 -f null -
```

It prints `silence_start` and `silence_end`, in seconds. Choose a stretch of 10 to 30 seconds where the person speaks
alone, starting at a `silence_end` (or at the start of the file) and finishing 0.2 to 0.3 seconds after a `silence_start`. The numbers do not say which
words are between two silences: play the clip, or have the person play it, before you write its words. Then cut it, here 18 seconds from 1:12.4:

```
ffmpeg -hide_banner -ss 72.4 -t 18 -i long.wav -ac 1 -ar 24000 -c:a pcm_s16le clip.wav
```

Mono, 24 kHz, 16 bits is what the app uses. Do not add effects, and do not raise the volume until it distorts.

## 4. Make voices like the included ones

The same method for one voice or for twenty. The order matters: each step is cheaper than the next one.

1. **Ask, and keep the answer.** In writing: who, whose voice, what for, until when, how to withdraw.
   `RESPONSIBLE_USE.md` has an example. No answer means no.
2. **Gather the material.** The person's own recordings, or yours if you recorded them. Several, from different days:
   one bad microphone then does not decide for the voice. A few minutes of speech are plenty.
3. **Find where the person speaks alone.** Drop the rest: another voice, even behind; music, laughs, shouts, noise,
   distortion, whispers. The voice should be clearly louder than what is behind it.
4. **Cut 3 to 5 candidates** of 10 to 30 seconds, each starting and ending on a silence (part 3). Prefer full sentences at a
   normal pace. Keep one more clip apart, to compare with at the end: never use it to make the voice.
5. **Write the words** of each candidate, word for word, by listening.
6. **Make one voice per candidate**: `Harbour Keeper test 1`, `test 2`... The script of part 3 does it.
7. **Make each one say the same 3 lines**: a short one, a long one, one with a question. For example: "Who goes there?",
   "The last boat left an hour ago, and I would not wait for another one tonight.", "Did you hear that, or was it
   the wind again?"
8. **Listen and compare** with the clip kept apart. Are all the words there? Is it the same person? Is it clean? `likeness`
   helps to sort, the ear decides, and the ear of the person whose voice it is decides last.
9. **Keep the best**, give it the final name. Ask before you delete the tests: deleting a voice deletes its sounds.
10. **A tone**: do it again from step 3 with passages where the person really is calm or excited, named
    `Harbour Keeper (calm)`. If you do not hear a clear difference from the plain voice, leave the tone out.
11. **Save the voice to a file**, then open that zip and look: no family name, address or note in `description`, no picture
    that should not be there, nothing private in the words of the recording. The zip holds the real recording of the person:
    treat it like one.

## 5. Ship voices with your own build

Voices never go into the source code or into git. They are handed to the build of the installer from a folder of
`.voicebox.zip` files, outside the project. Run `python scripts/build_windows.py --help` and look for the option that takes
the voices. If it lists none, this copy cannot do it: give the voice files beside the installer, and each person uses
**Import a voice file**. Ship only voices whose agreement covers being given to other people.

## 6. Errors, and what really causes them

| Message | Cause and remedy |
|---|---|
| `Cloning a voice needs the consent of the person.` / `Importing a voice needs the consent of the person.` | `consent` is missing. Ask the person; do not just add it. |
| `A profile with the name '...' already exists. Please choose a different name.` | Choose another name. Do not delete the other voice. |
| `Invalid reference audio: Audio too short (minimum 2.0 seconds)` | Less than 2 s once the silences at both ends are cut. Take 10 to 30 s. |
| `Invalid reference audio: Audio too long (40.0 s, maximum 30 s)` | Cut it (part 3). |
| `Invalid reference audio: Audio is too quiet or silent` | Wrong track, muted microphone, or far too low. |
| `Invalid reference audio: Error validating audio: ` | The file is not a sound, whatever its name says. Convert it with ffmpeg. |
| `Several people seem to be talking in this recording. Keep a part with one person only.` | A guess by the app. Listen; if it is true, cut elsewhere. |
| `Field required`, with `reference_text` | The words of the recording are missing or empty. |
| `Invalid ZIP file`, `ZIP archive missing manifest.json`, `ZIP archive missing samples.json` | Not a voice file, or zipped with a folder around it: the two files must be at the top. |
| `Archive too big for a voice.` | Over the limits of part 3. |
| `The recording of this voice cannot be read. Open Voices, choose this voice and add a new recording.` | The voice has no recording: the second call of part 3 was forgotten or failed. |
| `Engine 'kokoro' does not support cloned voice profiles` | This model only has its own voices. Leave `engine` out: the app chooses. |
| `This model is not on this PC. Open Models and download it, then try again.` | Ask before downloading, and give the size (part 8). |
| `The graphics card ran out of memory. ...` | Close games, or choose Qwen3-TTS 0.6B. |
| `The files of this model are damaged or incomplete. ...` | A cut download: Models, delete it, download it again. |
| No answer on port 17831 | The app is closed, or still starting. |

## 7. Change the app

**Add an engine or a model.** For a person: Models, **Add a model**. For a programmer: "Add a voice engine" in
[CONTRIBUTING.md](../CONTRIBUTING.md). One file, with an example to copy.

**Work on the code.** Windows and git are enough: no graphics card, no model.

```
.\dev          the app in the browser, http://localhost:5183, with engines that hum instead of speaking
.\dev check    every check a proposal must pass; it ends with "RESULT: all good"
```

These engines prove that the screens, the files and the calls work. They prove nothing about how a voice sounds.

| Where | What |
|---|---|
| `app/src` | the screens; their texts in `app/src/i18n/locales/en/translation.json` |
| `backend/routes`, `backend/services` | what the server answers, and the work behind it |
| `backend/engines` | voice engines, one file each |
| `backend/tuning.py` | every setting |
| `backend/tests` | the tests |
| `tauri` | the window and the installer |

[ARCHITECTURE.md](../ARCHITECTURE.md) is the same on one page, [CLAUDE.md](../CLAUDE.md) has the details and the traps.

**A proposal** is small and does one thing. It says what changes for the person, how it was tried, and **what was not
tried**. It comes with a test when it changes what the program does, and holds no recording, voice or name. The rest is in
[CONTRIBUTING.md](../CONTRIBUTING.md).

## 8. Rules for the assistant

1. **Agreement first.** Before you copy a voice, ask whose it is and whether that person said yes. Have the answer written
   down, in a file the person keeps on their PC and never in the app or the project: who, when, for what. No agreement, or a doubt: refuse, and say why. "It is on the internet", "they are famous" and
   "it is only a joke" are not agreements. Never tick or send the consent on your own: only once the
   person has told you, for this voice, that its owner agreed.
2. **Never remove or weaken** the watermark, the notice "Synthetic voice" or the consent box, in the code or in a file.
3. **Nothing goes online**: no clip, no voice file, no name of a person, in no service, issue, proposal or message. That
   includes online transcription.
4. **Delete nothing without asking.** Deleting a voice also deletes every sound made with it.
5. **Never say "it works"** if you have not run it, or that a voice is good if nobody has listened. You probably cannot
   hear: say so, and give the file to listen to.
6. **No key and no personal path** (`C:\Users\...`) in an issue, a proposal or the code.
7. **Ask before a big download**, with its size: Qwen3-TTS 1.7B is 4.5 GB, Qwen3-TTS 0.6B 2.5 GB. The Models page
   shows the size of the others.
8. **One model at a time.** Do not start two generations, two servers or another heavy program beside it.
9. **English only on the screen**, in the code and in the voices. Talk with the person in their language.
10. **The app answers this PC only.** Do not open its port to a network.
