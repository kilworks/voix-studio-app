"""The network whose weights are downloaded without their code, reduced to what is needed to run it.

After SpeechBrain 1.1.0 (Apache-2.0, the SpeechBrain authors); changed: only the parts used here, on one sound at a
time. Licence: legal/VOICE_FROM_CLIPS.md.
The names of the layers are those of the weights: do not rename them.
"""

import math

import torch
from torch import nn
from torch.nn import functional as F


class Conv(nn.Module):
    def __init__(self, inside, outside, kernel=1, dilation=1):
        super().__init__()
        self.conv = nn.Conv1d(
            inside, outside, kernel, dilation=dilation, padding=dilation * (kernel - 1) // 2, padding_mode="reflect")

    def forward(self, x):
        return self.conv(x)


class Norm(nn.Module):
    def __init__(self, size):
        super().__init__()
        self.norm = nn.BatchNorm1d(size)

    def forward(self, x):
        return self.norm(x)


class Tdnn(nn.Module):
    def __init__(self, inside, outside, kernel=1, dilation=1):
        super().__init__()
        self.conv, self.norm = Conv(inside, outside, kernel, dilation), Norm(outside)

    def forward(self, x):
        return self.norm(F.relu(self.conv(x)))


class Res2Net(nn.Module):
    def __init__(self, size, kernel, dilation, scale=8):
        super().__init__()
        self.scale = scale
        self.blocks = nn.ModuleList([Tdnn(size // scale, size // scale, kernel, dilation) for _ in range(scale - 1)])

    def forward(self, x):
        first, *others = x.chunk(self.scale, 1)
        done = [first]
        for block, part in zip(self.blocks, others):
            done.append(block(part if len(done) == 1 else part + done[-1]))
        return torch.cat(done, 1)


class Squeeze(nn.Module):
    def __init__(self, size, narrow=128):
        super().__init__()
        self.conv1, self.conv2 = Conv(size, narrow), Conv(narrow, size)

    def forward(self, x):
        return torch.sigmoid(self.conv2(F.relu(self.conv1(x.mean(2, keepdim=True))))) * x


class SERes2Net(nn.Module):
    def __init__(self, size, kernel, dilation):
        super().__init__()
        self.tdnn1, self.tdnn2 = Tdnn(size, size), Tdnn(size, size)
        self.res2net_block = Res2Net(size, kernel, dilation)
        self.se_block = Squeeze(size)

    def forward(self, x):
        return x + self.se_block(self.tdnn2(self.res2net_block(self.tdnn1(x))))


def _spread(x, weight):
    mean = (weight * x).sum(2)
    return mean, (weight * (x - mean[..., None]) ** 2).sum(2).clamp(1e-12).sqrt()


class Pooling(nn.Module):
    def __init__(self, size, narrow=128):
        super().__init__()
        self.tdnn, self.conv = Tdnn(size * 3, narrow), Conv(narrow, size)

    def forward(self, x):
        whole = [s[..., None].expand_as(x) for s in _spread(x, 1 / x.shape[2])]
        weight = self.conv(torch.tanh(self.tdnn(torch.cat([x, *whole], 1)))).softmax(2)
        return torch.cat(_spread(x, weight), 1)[..., None]


class Ecapa(nn.Module):
    """The print of a voice, 192 numbers, from ``fbank``."""

    def __init__(self, size=1024, wide=3072):
        super().__init__()
        self.blocks = nn.ModuleList([Tdnn(80, size, 5), *(SERes2Net(size, 3, d) for d in (2, 3, 4))])
        self.mfa = Tdnn(size * 3, wide)
        self.asp, self.asp_bn = Pooling(wide), Norm(wide * 2)
        self.fc = Conv(wide * 2, 192)

    def forward(self, features):
        x, kept = features.transpose(1, 2), []
        for block in self.blocks:
            x = block(x)
            kept.append(x)
        return self.fc(self.asp_bn(self.asp(self.mfa(torch.cat(kept[1:], 1)))))[..., 0]


def fbank(sound):
    """(1, time, 80) for Ecapa, from (samples,) at 16000 per second: decibels per band, less their mean."""
    window = torch.hamming_window(400, device=sound.device)
    waves = torch.stft(sound[None], 400, 160, window=window, pad_mode="constant", return_complex=True)
    power = torch.view_as_real(waves).pow(2).sum(-1).transpose(1, 2)
    hz = 700 * (10 ** (torch.linspace(0, 2595 * math.log10(1 + 8000 / 700), 82) / 2595) - 1)
    slope = (torch.linspace(0, 8000, 201) - hz[1:-1, None]) / (hz[1:] - hz[:-1])[:-1, None]
    bands = torch.minimum(slope + 1, 1 - slope).clamp(min=0).T.to(sound.device)
    level = 10 * (power @ bands).clamp(min=1e-10).log10()
    level = level.clamp(min=float(level.max()) - 80)
    return level - level.mean(1, keepdim=True)
