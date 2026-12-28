"""Last step of the build: what comes out is from this commit and agrees with itself, or the build fails.

    python scripts/verify_build.py <commit> <output folder> <server exe shipped in the installer> <GPU engine exe, or none> <models>
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def built(exe):
    done = subprocess.run([exe, "--build-info"], capture_output=True, text=True, check=True, timeout=900)
    return json.loads(done.stdout.strip().splitlines()[-1])


commit, out, server_exe, engine_exe = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4]
server = built(server_exe)
engine = built(engine_exe) if engine_exe != "none" else {"commit": commit, "pack": ""}
problems = [f"{name} is from commit {info['commit'] or '?'}, not {commit}"
            for name, info in (("the server", server), ("the GPU engine", engine)) if info["commit"] != commit]
if engine["pack"]:
    problems.append("the GPU engine carries the pin of an earlier pack and would call itself outdated")
whole = hashlib.sha256()
for name, size, expected in server["parts"]:
    piece = hashlib.sha256()
    with (out / name).open("rb") as handle:
        while block := handle.read(1 << 20):
            piece.update(block)
            whole.update(block)
    if (out / name).stat().st_size != size or piece.hexdigest() != expected:
        problems.append(f"{name} is not the piece the installer expects")
if engine_exe == "none":
    if server["parts"] or server["pack"] or list(out.glob("voix-studio-gpu*")):
        problems.append("a processor-only build must neither ask for a graphics pack nor deliver one")
elif not server["parts"] or whole.hexdigest() != server["pack"]:
    problems.append("the pieces together are not the pack the installer expects")
if problems:
    raise SystemExit("BUILD REFUSED: " + "; ".join(problems))
# the processor server alone must really load a model, not only start (see try_server.py)
subprocess.run([sys.executable, Path(__file__).with_name("try_server.py"), server_exe, sys.argv[5]], check=True)
print("build verified: commit", commit, "| pieces", len(server["parts"]), "| pack", server["pack"])
