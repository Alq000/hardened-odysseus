"""Universal Brain Model (facebook/universal-brain-base, local copy /models-cc/eeg/ubm-base, offline) as a decoder.

Input: epochs from the runner with the UBM paradigm settings (continuous data band-passed 0.1-75 Hz, resampled to
200 Hz BEFORE epoching, as in pretraining). Here: per-channel robust scaling with statistics from the TRAINING data
only (pretraining fits it per recording; fitting on the test recording would use test data), clamp +-20, electrode
positions in MNI305 metres taken from UBM's own position extractor (standard 10-05 montage).
  ubm_frozen: encoder frozen; features = per-channel token means (channels x 768) -> logistic regression
              (C tuned by inner CV on training data).
  ubm_ft:     encoder + linear head over the mean token, fine-tuned (encoder lr 1e-5, head 1e-3), early stopping on
              a slice of the training data.
"""
from __future__ import annotations

import functools
import os

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from pipelines import INNER_CV, TorchClassifier

CKPT = os.environ.get("UBM_CKPT", "/models-cc/eeg/ubm-base")
PARADIGM = {"fmin": 0.1, "fmax": 75.0, "resample": 200.0}
os.environ.setdefault("HF_HUB_OFFLINE", "1")


@functools.lru_cache(maxsize=1)
def _encoder():
    from universal_brain import load_encoder
    return load_encoder(CKPT, device="eeg", progress=False)


@functools.lru_cache(maxsize=8)
def positions(ch_names: tuple[str, ...]):
    """(channels, 3) MNI305 positions exactly as UBM's processor computes them, via a 60 s dummy recording."""
    import mne
    from universal_brain import load_processor
    info = mne.create_info(list(ch_names), 200.0, "eeg")
    raw = mne.io.RawArray(np.random.default_rng(0).standard_normal((len(ch_names), 12000)) * 1e-5, info,
                          verbose=False)
    raw.set_montage("standard_1005", on_missing="raise")
    return load_processor(CKPT, device="eeg")(raw, duration=8.0)["channel_positions"][0]


class _Scale:
    def fit(self, X):
        flat = X.transpose(1, 0, 2).reshape(X.shape[1], -1)
        self.c = np.median(flat, 1)[None, :, None]
        q75, q25 = np.percentile(flat, [75, 25], axis=1)
        self.s = np.where(q75 - q25 > 0, q75 - q25, 1.0)[None, :, None]
        return self

    def __call__(self, X):
        return np.clip((X - self.c) / self.s, -20, 20)


class UBMFrozen(BaseEstimator, ClassifierMixin):
    def __init__(self, ch_names=()):
        self.ch_names = ch_names

    def _feats(self, X):
        import torch
        enc = _encoder()
        x = torch.as_tensor(self.scale_(X), dtype=torch.float32)
        pos = positions(tuple(self.ch_names)).expand(len(x), -1, -1)
        with torch.no_grad():
            tok = enc(x=x, channel_positions=pos)              # (n, ch*patches, 768), channel-major
        n, c = len(x), x.shape[1]
        return tok.reshape(n, c, -1, tok.shape[-1]).mean(2).reshape(n, -1).numpy()

    def fit(self, X, y):
        self.scale_ = _Scale().fit(X)
        self.clf_ = GridSearchCV(make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000)),
                                 {"logisticregression__C": [1e-3, 1e-2, 1e-1, 1.0]}, cv=INNER_CV)
        self.clf_.fit(self._feats(X), y)
        self.classes_ = self.clf_.classes_
        return self

    def predict_proba(self, X):
        return self.clf_.predict_proba(self._feats(X))

    def predict(self, X):
        return self.clf_.predict(self._feats(X))


def _ft_build(ch_names):
    import copy
    import torch

    class Net(torch.nn.Module):
        def __init__(self, n_cls):
            super().__init__()
            self.enc = copy.deepcopy(_encoder())
            self.head = torch.nn.Linear(768, n_cls)
            self.register_buffer("pos", positions(tuple(ch_names)).clone())

        def forward(self, x):
            tok = self.enc(x=x, channel_positions=self.pos.expand(len(x), -1, -1))
            return self.head(tok.mean(1))

    return lambda n_ch, n_t, n_cls: Net(n_cls)


class UBMFineTune(TorchClassifier):
    def __init__(self, ch_names=(), epochs=40, patience=8, seed=0):
        super().__init__(build=None, epochs=epochs, lr=1e-3, batch=16, patience=patience, seed=seed)
        self.ch_names = ch_names

    def fit(self, X, y):
        self.scale_ = _Scale().fit(X)
        self.prep = self.scale_
        self.build = _ft_build(self.ch_names)
        return super().fit(X, y)

    def _param_groups(self, model):
        # tiny learning rate for the pretrained encoder, normal for the new head
        return [{"params": model.enc.parameters(), "lr": 1e-5}, {"params": model.head.parameters(), "lr": 1e-3}]


REGISTRY = {"ubm_frozen": lambda sfreq, ch_names=(): UBMFrozen(ch_names),
            "ubm_ft": lambda sfreq, ch_names=(): UBMFineTune(ch_names)}


# ---------------------------------------------------------------- experiment variant (MI_UBM="key=val,...")
#   head=mean|chan|attn  mean: mean of all tokens (as ubm_ft / the EEG-FM-Compass protocol); chan: per-channel token
#                        means -> concatenated -> linear; attn: learned-query attention pooling over tokens
#   warm=N               head-only epochs before the encoder is unfrozen
#   lr=1e-5              encoder learning rate (top layer); lld=0.75 layer-wise decay towards the embeddings
#   ep=40 pat=8          max epochs / early-stopping patience (patience starts after warmup)
def _ubm_cfg():
    cfg = {"head": "mean", "warm": 0, "lr": 1e-5, "lld": 1.0, "ep": 40, "pat": 8}
    for kv in filter(None, os.environ.get("MI_UBM", "").split(",")):
        k, v = kv.split("=")
        cfg[k] = v if k == "head" else float(v)
    return cfg


def _ft2_build(ch_names, head):
    import copy
    import torch

    class Net(torch.nn.Module):
        def __init__(self, n_cls):
            super().__init__()
            self.enc = copy.deepcopy(_encoder())
            self.register_buffer("pos", positions(tuple(ch_names)).clone())
            c = len(ch_names)
            if head == "chan":
                self.norm = torch.nn.LayerNorm(768)
                self.head = torch.nn.Sequential(torch.nn.Dropout(0.3), torch.nn.Linear(c * 768, n_cls))
            elif head == "attn":
                self.q = torch.nn.Parameter(torch.randn(768) * 0.02)
                self.head = torch.nn.Linear(768, n_cls)
            else:
                self.head = torch.nn.Linear(768, n_cls)

        def forward(self, x):
            tok = self.enc(x=x, channel_positions=self.pos.expand(len(x), -1, -1))     # (n, c*patches, 768)
            if head == "chan":
                n, c = len(x), x.shape[1]
                return self.head(self.norm(tok.reshape(n, c, -1, tok.shape[-1]).mean(2)).flatten(1))
            if head == "attn":
                w = torch.softmax(tok @ self.q / 768 ** 0.5, dim=1)
                return self.head((w.unsqueeze(-1) * tok).sum(1))
            return self.head(tok.mean(1))

    return lambda n_ch, n_t, n_cls: Net(n_cls)


class UBMFineTune2(TorchClassifier):
    def __init__(self, ch_names=(), seed=0):
        self.cfg = _ubm_cfg()
        super().__init__(build=None, epochs=int(self.cfg["ep"]), lr=1e-3, batch=16, patience=int(self.cfg["pat"]),
                         seed=seed)
        self.ch_names = ch_names
        self.warm_epochs = int(self.cfg["warm"])

    def _param_groups(self, model):
        import re
        lr, lld = self.cfg["lr"], self.cfg["lld"]
        groups, head = {}, []
        for n, p in model.named_parameters():
            if not n.startswith("enc."):
                head.append(p)
                continue
            m = re.search(r"encoder\.layers\.(\d+)\.", n)
            depth = 11 - int(m.group(1)) if m else (12 if "encoder.norm" not in n else 0)   # embeddings deepest
            groups.setdefault(depth, []).append(p)
        return [{"params": ps, "lr": lr * lld ** d} for d, ps in groups.items()] + [{"params": head, "lr": 1e-3}]

    def _on_epoch(self, ep, model):                 # head-only warmup
        model.enc.requires_grad_(ep >= self.warm_epochs)

    def fit(self, X, y, X_pre=None, y_pre=None):
        """X_pre/y_pre (optional, already scaled per subject): other subjects' data, fine-tuned on first."""
        self.scale_ = _Scale().fit(X)
        self.build = _ft2_build(self.ch_names, self.cfg["head"])
        self.pre_model_ = None
        if X_pre is not None:
            stage = UBMFineTune2(self.ch_names, self.seed)
            stage.cfg = dict(self.cfg, ep=min(self.cfg["ep"], 15), pat=4)
            stage.epochs, stage.patience, stage.warm_epochs = 15, 4, int(self.cfg["warm"])
            stage.scale_ = None
            stage.prep = None                         # X_pre is scaled per subject already
            stage.build = self.build
            stage.pre_model_ = None
            TorchClassifier.fit(stage, X_pre, np.asarray(y_pre))
            assert list(stage.classes_) == list(np.unique(y)), (stage.classes_, np.unique(y))
            self.pre_model_ = stage.model_
            self.warm_epochs = 0                      # the head is trained already
        self.prep = self.scale_
        return super().fit(X, y)


REGISTRY["ubm_ft2"] = lambda sfreq, ch_names=(): UBMFineTune2(ch_names)
