"""The steps shipped with Voix Studio. Where each comes from, its licence and its size are written here.

Chosen to run on a processor. Every weight is at a fixed version and checked by its sha256.
"""

from pathlib import Path

import numpy as np

from .rules import LONGEST_S
from .steps import SPEECH_RATE, STEPS, EchoRemover, Separator, SoundTagger, Speech, SpeechFinder, VoicePrinter, Writer, check


def _session(path: Path):
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 2  # small models: more threads wait for each other longer than they work
    return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class DeepFilterVoice(Separator):
    """Noise, game and alerts taken away, faster than the sound on a processor. Loud music stays in part.

    The calculation around the network is after Rikorose/DeepFilterNet (MIT or Apache-2.0).
    """

    name, licence = "DeepFilterNet 3", "MIT"
    repo, revision = "soniqo/DeepFilterNet3-ONNX", "63d8ba442ba900143c468b798e94a04009b2f0c9"
    files = {"deepfilter.onnx": (8608859, "e1157049059434ae0d5857e32c812abea227b975e946b2eb64d001abbce156d3")}
    session = None

    RATE, SIZE, HOP, BANDS, LOW, KEEP = 48000, 960, 480, 32, 96, 0.99

    def load(self, folder, device):
        self.session = _session(folder / "deepfilter.onnx")
        self.window = np.sin(np.pi / 2 * np.sin(np.pi * (np.arange(self.SIZE) + 0.5) / self.SIZE) ** 2)
        self.band = np.repeat(np.arange(self.BANDS), self.widths())  # of each frequency

    def unload(self):
        self.session = None

    @classmethod
    def widths(cls):
        """How many frequencies in each band, as the ear hears them."""
        ear = 24.7 * 9.265
        top = 9.265 * np.log1p(cls.RATE / 2 / ear)
        widths, before, over = [], 0, 0
        for i in range(1, cls.BANDS + 1):
            end = round(ear * (np.exp(i * top / cls.BANDS / 9.265) - 1) / (cls.RATE / cls.SIZE))
            count = end - before - over
            over = max(0, 2 - count)
            widths.append(max(2, count))
            before = end
        widths[-1] += 1
        widths[-1] -= sum(widths) - (cls.SIZE // 2 + 1)
        return widths

    def voice(self, sound):
        import soxr

        made = self._clean(soxr.resample(sound.mean(0), 44100, self.RATE))
        made = soxr.resample(made, self.RATE, 44100)[: sound.shape[1]]
        made = np.pad(made, (0, sound.shape[1] - len(made))).astype(np.float32)
        return np.stack([made, made])

    def _clean(self, sound):
        count = len(sound) // self.HOP + 2
        padded = np.pad(sound, (self.HOP, (count + 1) * self.HOP - self.HOP - len(sound)))
        frames = np.lib.stride_tricks.sliding_window_view(padded, self.SIZE)[:: self.HOP]
        waves = np.fft.rfft(frames * self.window) / self.SIZE
        power = np.zeros((len(waves), self.BANDS))
        np.add.at(power.T, self.band, (np.abs(waves) ** 2).T)
        level = 10 * np.log10(power / np.bincount(self.band) + 1e-10)
        level = (level - self._habit(level, -60, -90)) / 40
        low = waves[:, : self.LOW]
        shape = low / np.sqrt(self._habit(np.abs(low), 0.001, 0.0001))
        entry = {"feat_erb": level[None, None], "feat_spec": np.stack([shape.real, shape.imag])[None]}
        mask, turn = self.session.run(["erb_mask", "df_coefs"], {k: v.astype(np.float32) for k, v in entry.items()})
        made = waves * mask[0, 0][:, self.band]
        turn = turn[0, ..., 0] + 1j * turn[0, ..., 1]  # each low frequency from five moments around it
        around = np.pad(low, ((2, 2), (0, 0)))
        made[:, : self.LOW] = sum(turn[i] * around[i : i + len(low)] for i in range(5))
        pieces = np.fft.irfft(made * self.SIZE, self.SIZE) * self.window
        out = np.zeros((len(pieces) + 1, self.HOP))
        out[:-1] += pieces[:, : self.HOP]
        out[1:] += pieces[:, self.HOP :]
        return out.ravel()[self.HOP : self.HOP + len(sound)]

    def _habit(self, values, first, last):
        """The average of each band over the last second, itself included."""
        from scipy.signal import lfilter

        start = np.linspace(first, last, values.shape[1])[None] * self.KEEP
        return lfilter([1 - self.KEEP], [1, -self.KEEP], values, axis=0, zi=start)[0]


class WpeEcho(EchoRemover):
    """Weighted prediction error, after fgnt/nara_wpe (MIT, Copyright (c) 2018 Paderborn University): what a sound
    owes to the sound a moment before is taken away. A calculation, without a model."""

    name, licence = "Weighted prediction error", "MIT"
    # On made-up rooms, one microphone: 40 and 5 took 1 to 3 dB of late echo away, 10 and 3 (the usual) almost none
    TAPS, DELAY, ROUNDS = 40, 5, 3

    def dry(self, sound, rate):
        from scipy.signal import istft, stft
        from threadpoolctl import threadpool_limits

        size = 2 ** round(np.log2(rate * 0.032))
        if len(sound) < size * (self.TAPS + self.DELAY):
            return sound
        _, _, waves = stft(sound, nperseg=size, noverlap=size * 3 // 4)
        with threadpool_limits(1):  # small matrices: with every thread it is more than ten times slower
            made = np.stack([self._band(band) for band in waves])
        return istft(made, nperseg=size, noverlap=size * 3 // 4)[1][: len(sound)].astype(np.float32)

    def _band(self, heard):
        past = np.zeros((self.TAPS, len(heard)), complex)
        for i in range(self.TAPS):
            past[i, self.DELAY + i :] = heard[: len(heard) - self.DELAY - i]
        kept = heard
        for _ in range(self.ROUNDS):
            power = np.abs(kept) ** 2
            weighted = past / np.maximum(power, 1e-10 * power.max() + 1e-20)
            square = weighted @ past.conj().T
            square += np.eye(self.TAPS) * (1e-8 * np.trace(square).real / self.TAPS + 1e-20)
            kept = heard - np.linalg.solve(square, weighted @ heard.conj()).conj() @ past
        return kept


class PyannoteSpeech(SpeechFinder):
    """Who speaks at each instant, up to three people, in windows of ten seconds."""

    name, licence = "pyannote segmentation 3.0", "MIT"
    repo, revision = "onnx-community/pyannote-segmentation-3.0", "733a93b6473d019a773298e08cefa686894b1854"
    files = {"onnx/model.onnx": (5986908, "057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25")}
    session = None

    WINDOW, STEP, FRAME, FIRST = 160000, 270 * 296, 270, 495  # samples: a window, the next one, a frame, its middle

    def load(self, folder, device):
        self.session = _session(folder / "onnx/model.onnx")

    def unload(self):
        self.session = None

    def speech(self, sound):
        count = max(0, len(sound) - self.FIRST) // self.FRAME + 1
        somebody, several, seen = np.zeros(count), np.zeros(count), np.zeros(count)
        entry = self.session.get_inputs()[0].name
        for begin in range(0, max(1, len(sound) - self.WINDOW + self.STEP), self.STEP):
            piece = sound[begin : begin + self.WINDOW]
            piece = np.pad(piece, (0, self.WINDOW - len(piece))).astype(np.float32)
            chances = np.exp(self.session.run(None, {entry: piece[None, None]})[0][0])  # 0: nobody, 4 to 6: two people
            first = begin // self.FRAME
            chances = chances[: count - first]
            here = slice(first, first + len(chances))
            somebody[here] += 1 - chances[:, 0]
            several[here] += chances[:, 4:].sum(1)
            seen[here] += 1
        heard = seen > 0  # the last window stops a few hundredths before the end
        return self._cut(somebody[heard] / seen[heard], several[heard] / seen[heard], len(sound) / SPEECH_RATE)

    def _cut(self, somebody, several, end):
        """Stretches with the same number of people, none longer than a part."""
        state = np.where(somebody <= 0.5, 0, np.where(several > 0.5, 2, 1))
        found, begin = [], 0
        longest = int(LONGEST_S * SPEECH_RATE / self.FRAME)
        for i in range(1, len(state) + 1):
            if i < len(state) and state[i] == state[begin]:
                continue
            while state[begin] and i - begin > longest:  # nobody breathes: cut at the weakest moment
                half = begin + longest // 2
                weakest = half + int(np.argmin(somebody[half : begin + longest]))
                found.append(self._speech(begin, weakest, state[begin], end))
                begin = weakest
            if state[begin]:
                found.append(self._speech(begin, i, state[begin], end, i == len(state)))
            begin = i
        return found

    def _speech(self, first, last, state, end, to_the_end=False):
        at = lambda frame: min(end, (frame * self.FRAME + self.FIRST - self.FRAME / 2) / SPEECH_RATE)  # noqa: E731
        return Speech(0.0 if first == 0 else at(first), end if to_the_end else at(last), bool(state == 2))


class EcapaPrint(VoicePrinter):
    name, licence = "ECAPA-TDNN", "Apache-2.0"
    repo, revision = "speechbrain/spkrec-ecapa-voxceleb", "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
    files = {"embedding_model.ckpt": (83316686, "0575cb64845e6b9a10db9bcb74d5ac32b326b8dc90352671d345e2ee3d0126a2")}

    model = None

    def load(self, folder, device):
        import torch

        from .networks import Ecapa

        with torch.device("meta"):  # empty: the weights are read once, straight from the file
            network = Ecapa()
        # weights_only: a checkpoint is a pickle, nothing but numbers may come out of it
        weights = torch.load(folder / "embedding_model.ckpt", map_location="cpu", weights_only=True, mmap=True)
        network.load_state_dict(weights, assign=True)
        self.model, self.device = network.eval().to(device), device

    def unload(self):
        self.model = None

    def voice_print(self, sound):
        import torch

        from .networks import fbank

        sound = np.pad(sound, (0, max(0, SPEECH_RATE // 2 - len(sound)))).astype(np.float32)
        with torch.inference_mode():
            vector = self.model(fbank(torch.from_numpy(sound).to(self.device)))[0].cpu().numpy()
        return vector / (np.linalg.norm(vector) + 1e-9)


class AstSounds(SoundTagger):
    name, licence = "Audio Spectrogram Transformer", "BSD-3-Clause"
    repo, revision = "MIT/ast-finetuned-audioset-10-10-0.4593", "f826b80d28226b62986cc218e5cec390b1096902"
    files = {
        "config.json": (26763, "a93d525511d77e8ecc933d09674b85099815bbbb417c228a4edd655e252fb9ff"),
        "preprocessor_config.json": (297, "8d04ba5a9c6fca5d39d0de2b1fd05ecf79deb589fbba279728bbebac39934231"),
        "model.safetensors": (346404948, "ae0c1e2ad4e1381d851fa9bf298ba13ebc9c5a914cdee2dbe427a6583869924d"),
    }
    LABELS = {
        "laugh": ("Laughter", "Baby laughter", "Giggle", "Snicker", "Belly laugh", "Chuckle, chortle"),
        "shout": ("Shout", "Bellow", "Whoop", "Yell", "Screaming"),
        "music": ("Music", "Singing", "Rapping"),
    }
    WINDOW = 10 * SPEECH_RATE  # what the model hears at once
    model = None

    def load(self, folder, device):
        from transformers import ASTFeatureExtractor, ASTForAudioClassification

        self.features = ASTFeatureExtractor.from_pretrained(folder, local_files_only=True)
        self.model = ASTForAudioClassification.from_pretrained(folder, local_files_only=True).eval().to(device)
        self.device = device

    def unload(self):
        self.model = None

    def tags(self, sound):
        import torch

        pieces = [sound[i : i + self.WINDOW] for i in range(0, max(1, len(sound)), self.WINDOW)]
        pieces = [p for p in pieces if len(p) >= SPEECH_RATE] or pieces[:1]
        numbers = {name: number for number, name in self.model.config.id2label.items()}
        highest = np.zeros(len(numbers))
        for piece in pieces:
            entry = self.features(piece, sampling_rate=SPEECH_RATE, return_tensors="pt").to(self.device)
            with torch.inference_mode():
                highest = np.maximum(highest, torch.sigmoid(self.model(**entry).logits[0]).cpu().numpy())
        return {tag: float(max(highest[int(numbers[name])] for name in names)) for tag, names in self.LABELS.items()}


class WhisperWords(Writer):
    name, licence = "Whisper base", "Apache-2.0"
    repo, revision = "openai/whisper-base", "e37978b90ca9030d5170a5c07aadb050351a65bb"
    files = {
        "added_tokens.json": (34604, "9715fd2243b6f06a5858b5e32950d2853f73dd5bc201aafcf76f5082a2d8acd1"),
        "config.json": (1983, "a153c53883a6799b6f056b4a8d1a515c9926d03994682ba88a7616618d7da0c1"),
        "generation_config.json": (3807, "444b3f636d2fff89dd9ecf549e2a085b61f7ff0fa0246d4628bac6a3b8cc9ba4"),
        "merges.txt": (493869, "2df2990a395e35e8dfbc7511e08c12d56018d8d04691e0133e5d63b21e154dc6"),
        "model.safetensors": (290403936, "07cadb9f25677c8d50df603e66a98fbd842cce45047139baeb16e6219a1e807b"),
        "normalizer.json": (52666, "bf1c507dc8724ca9cf9903640dacfb69dae2f00edee4f21ceba106a7392f26dd"),
        "preprocessor_config.json": (184990, "9b5cd03a36fbb8a627c64d98a5b5b126ead95a77720723944487311f0110b666"),
        "special_tokens_map.json": (2194, "e67ae3a0aaa99abcd9f187138e12db1f65c16a14761c50ef10eef2c174a7a691"),
        "tokenizer.json": (2480466, "27fc476bfe7f17299480be2273fc0608e4d5a99aba2ab5dec5374b4482d1a566"),
        "tokenizer_config.json": (282683, "2a4c4281cf9f51ac6ccc406fdc711a087afe6530f671fa7b80953edc498275ce"),
        "vocab.json": (835550, "8f680bba319e01a653d2e8a5dbc17a9157179e0576e6ce74ce0c06356c6e24f9"),
    }
    model = None

    def load(self, folder, device):
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        self.reader = WhisperProcessor.from_pretrained(folder, local_files_only=True)
        self.model = WhisperForConditionalGeneration.from_pretrained(folder, local_files_only=True).eval().to(device)
        self.device = device

    def unload(self):
        self.model = None

    def written(self, sound):
        import torch

        # Parts and lines are far under the 30 seconds it hears at once
        entry = self.reader(sound, sampling_rate=SPEECH_RATE, return_tensors="pt").input_features.to(self.device)
        with torch.inference_mode():
            found = self.model.generate(entry, max_new_tokens=200, language="en", task="transcribe")
        return self.reader.batch_decode(found, skip_special_tokens=True)[0].strip()


for kind, step in {
    "voice_alone": DeepFilterVoice, "echo": WpeEcho, "speech": PyannoteSpeech, "who": EcapaPrint, "sounds": AstSounds,
    "words": WhisperWords,
}.items():
    check(kind, step)
    STEPS[kind] = step
