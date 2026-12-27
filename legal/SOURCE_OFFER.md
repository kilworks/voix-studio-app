# Source offer

The source code of Voicebox and of this modified copy, Voix Studio, is MIT licensed. The installers and server archives
built from it bundle GPL-3.0 components, so those binaries are distributed under the GNU General Public License,
version 3 (the full text is in `GPL-3.0.txt`, next to this file).

The GPL-3.0 components are:

- pedalboard 0.9.20 (GPL-3.0, Spotify)
- espeak-ng 1.52.0 (GPL-3.0-or-later), bundled by espeakng-loader
- the csukuangfj fork of espeak-ng (GPL-3.0-or-later, commit ed530aa11304), statically linked into piper_phonemize
- phonemizer-fork (GPL-3.0)
- pykakasi (GPL-3.0-or-later)
- piper_phonemize (GPL-3.0)

`THIRD_PARTY_NOTICES.md` lists every bundled third-party package with its version and licence.

## If you received a binary

It must have come with, or next to, the files listed below. If one is missing, ask the person or the project that gave
you the binary: they owe it to you. The authors of Voicebox did not build it.

## If you give a binary to somebody

Whoever receives it must also receive, at the same place and free of charge:

1. `GPL-3.0.txt` and `THIRD_PARTY_NOTICES.md`, and the MIT `LICENSE`;
2. the source of the GPL-3.0 components: `gpl-sources-0.7.3.tar.gz`, from the Voicebox 0.7.3 release
   (sha256 c766f202982f26951181133c6d2d41faf1e76fd95a4e655f3f344e2dd4d3509e), or made again with
   `scripts/fetch-gpl-sources.sh`;
3. the source of this copy at the commit the binary was built from, with the script that builds it. This is the
   `voix-studio-sources-<commit>.tar.gz` archive that `scripts/build_windows.py` writes next to the installer.
4. the source of the LGPL libraries (soxr, num2words, libsndfile with LAME and mpg123): `lgpl-sources-0.7.3.tar.gz`,
   next to the public installer.

This applies as soon as the application is handed to someone else, even privately. You may not add conditions that
the GPL does not have.
