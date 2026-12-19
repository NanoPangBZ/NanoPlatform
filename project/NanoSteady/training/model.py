"""NanoSteady motion V1: early-fusion dual-frame CNN with a time-delta input."""

import torch
from torch import nn

WIDTH, HEIGHT, OUTPUT_SCALE = 160, 96, 16.0


def conv(in_channels, out_channels, stride=1, groups=1, kernel=3):
    return nn.Sequential(nn.Conv2d(in_channels, out_channels, kernel, stride, kernel // 2,
                                   groups=groups, bias=False),
                         nn.BatchNorm2d(out_channels), nn.ReLU())


def depthwise(in_channels, out_channels, stride):
    return nn.Sequential(conv(in_channels, in_channels, stride, groups=in_channels),
                         conv(in_channels, out_channels, kernel=1))


class MotionNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(conv(2, 12, 2), depthwise(12, 24, 2), depthwise(24, 24, 1),
                                     depthwise(24, 32, 2), depthwise(32, 48, 1), depthwise(48, 64, 2),
                                     nn.AvgPool2d(2), nn.Flatten())
        self.embedding = nn.Sequential(nn.Linear(961, 32), nn.ReLU())
        self.regression = nn.Linear(32, 2)

    def forward(self, frames, dt):
        features = self.encoder(frames)
        return self.regression(self.embedding(torch.cat((features, dt), dim=1)))


def decode(values, original_sizes):
    """original_sizes is [..., 2], storing width then height."""
    return values * OUTPUT_SCALE * original_sizes / values.new_tensor([WIDTH, HEIGHT])
