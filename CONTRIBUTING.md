# Contributing

## Set up

Windows 10 or 11, [git](https://git-scm.com/downloads) and about 3 GB of free disk. In a terminal, in this folder:

```
.\dev
```

It installs [uv](https://docs.astral.sh/uv/) and [bun](https://bun.sh) with winget if they are missing, then Python 3.12
and the libraries, apart from yours, then prints an address to open. Ctrl+C stops it. There is no voice in it: stand-in
engines hum. The watermark, the files and the screens are the real ones. A text that starts with "fail" makes the engine
fail, to see the errors. The screen follows your changes at once; after a change in `backend`, start `dev` again.

What you make there is in `tmp/dev`, never in the voices of an installed Voix Studio. Delete the folder to start afresh.

On a Mac or Linux, install uv and bun, then `uv run scripts/dev.py`. Nobody has tested it there yet.

## Propose a change

1. For more than a small fix, open an issue first and say what you want to change.
2. Fork, make a branch, change as little as possible. [ARCHITECTURE.md](ARCHITECTURE.md) says where.
3. Run the checks, the same that run on GitHub:

   ```
   .\dev check
   ```

   It must end with `RESULT: all good`.
4. Add a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md) if a person using the app sees the difference.
5. Open the pull request. The first time, the owner has to start the checks. A merged change is in the next trial
   installer.

**Your change as an installer.** In your own fork: Actions, "Trial installer", "Run workflow", choose your branch. The
installer is at the bottom of the page of that run. It uses the processor, and it is for trying: do not hand it over.

## Add a voice engine

One file, one line.

1. Copy [backend/engines/example.py](backend/engines/example.py) to `backend/engines/<name>.py`. The comments say what to
   write, [backend/engines/base.py](backend/engines/base.py) says what each word means.
2. Add its class to `ENGINES` in [backend/engines/\_\_init\_\_.py](backend/engines/__init__.py).
3. `.\dev` shows it in the app: on the Models page, and in the voices to choose from.
4. `.\dev check` runs [backend/tests/test_engines.py](backend/tests/test_engines.py) on it: what it declares is true, the
   voice asked for is the one that speaks, a voice it does not have is refused, and the app puts the watermark, not the
   engine.

An engine with weights names a repository, a fixed version and the SHA-256 of each file. GitHub does not download them:
run the check on your PC with the model there, and say so in the proposal. Python libraries it needs go in
`backend/requirements.txt`, and in the list at the top of `scripts/dev.py` if they are small.

## Rules

A proposal that breaks one of these is refused. The checks see part of them, a person reads the rest.

| Rule | Checked by |
|---|---|
| The watermark and the "Synthetic voice" notice stay on every sound. The consent box stays. | `scripts/check.py`, `test_engines.py` |
| No recording and no voice profile in the project or in a proposal, pictures and issues included. No key, no personal path or address. | `scripts/check_leaks.py` |
| No name of a real person. The voices included in the installer are added when it is built, never here. A voice is made with the agreement of the person, in writing: [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md). | a person |
| No model that runs code: weights in safetensors or onnx, no `pickle`, no `trust_remote_code`. | `test_engines.py`, for the engines |
| Weights whose licence allows a game that is sold. | `test_engines.py`, for the engines |
| Nothing is contacted unless the person asks for it. | a person |

## Licence

What you propose is under the [MIT licence](LICENSE) of the project, and you have the right to give it. Code or files
taken from somewhere else: say from where, with their licence. The GPL-3.0 parts and the libraries of the installer are
listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): a new library must be added there
(`scripts/generate-third-party-notices.py`).

## Versions

Every merge makes a trial installer, kept 14 days on the Actions page. Nothing is released by itself, no workflow can
write to this repository. For a version, the owner:

1. gives "Unreleased" its number and date in `CHANGELOG.md`, and the same number to the files `.bumpversion.cfg` lists;
2. builds the installer and the graphics engine on their own PC with `scripts/build_windows.py`, which tries them;
3. puts the files in a draft release, then presses "Publish release".
