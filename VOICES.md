# Included voices

Voix Studio comes with a few voices, ready the first time it opens. Each one is a short real recording of a person,
which the voice model imitates. What the application makes with it is synthetic speech, with a watermark and the
"Synthetic voice" notice.

| Voice | Tones |
|---|---|
| Alexis | neutral, calm |
| cobbruvs | neutral |
| D-Tan | neutral, calm, excited |
| Ice Poseidon | neutral, calm, excited |
| Nanatty | neutral, calm, excited |
| Nick White | neutral |
| Suspendas | neutral, excited |

These people agreed to share their voice for free use. The agreement covers the voice only: do not present a sound you
made as something the person really said.

The voices are not part of the code. The MIT licence of this repository does not cover them, and the files are not in
git: they are in the installer and in `Voix.Studio_starter-voices.zip`, next to it on the release page.

## Remove a voice

- From your PC: open the menu next to the voice and choose Delete. It does not come back, even after an update.
- From the application, if it is your voice: write to us in private at
  https://github.com/kilworks/voix-studio-app/security/advisories/new. Only the maintainers read it. The
  voice is taken out of the next version and of the files offered for download. Copies already installed stay where they are.

## Make your own set

You need the agreement of every person. Ask them in writing, say that the recording itself will be given to others, and
let them hear the result first.

1. In Voix Studio, add each voice from 10 to 20 seconds of clear speech by one person, without music. For another tone,
   add a second voice named `Name (calm)` or `Name (excited)`.
2. Listen to what is said in the recording: no other person's name, no address, nothing private. It will be public.
3. Menu next to the voice, "Save to a file". Put all the `.voicebox.zip` files in one folder.
4. Clean them. This keeps the name, the language, the model, the text and the sound, and nothing else:
   `python scripts/starter_voices.py clean <your folder> <clean folder>`
   It prints every text. Read them again.
5. Build with `--starter-voices <clean folder>` (see "Building the Windows installer" in CLAUDE.md).
6. Check the result: `python scripts/starter_voices.py installer <setup.exe> starter-voices.sha256.txt`. It accepts
   exactly the voices of that list and nothing else.

Without step 5 the build works too: the application starts with no voice, and each person adds their own.
