"""The compared decoders. Each is a factory returning an sklearn-style estimator with fit(X, y) / predict_proba(X),
X = (trials, channels, samples) float64 in volts at the dataset's rate (each pipeline resamples/filters itself).
Hyper-parameters are tuned by GridSearchCV on the TRAINING sessions only."""
from __future__ import annotations

import os

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer
from scipy.signal import butter, sosfiltfilt

INNER_CV = StratifiedKFold(5, shuffle=True, random_state=0)


def bandpass(lo: float, hi: float, sfreq: float):
    sos = butter(4, [lo, hi], btype="band", fs=sfreq, output="sos")
    return FunctionTransformer(lambda X: sosfiltfilt(sos, X, axis=-1))


def csp_lda(sfreq: float):
    from mne.decoding import CSP
    pipe = Pipeline([("bp", bandpass(8, 30, sfreq)), ("csp", CSP(n_components=6, log=True, reg="ledoit_wolf")),
                     ("lda", LinearDiscriminantAnalysis())])
    return GridSearchCV(pipe, {"csp__n_components": [4, 6, 8]}, cv=INNER_CV, n_jobs=1)


def riemann(sfreq: float):
    from pyriemann.estimation import Covariances
    from pyriemann.tangentspace import TangentSpace
    pipe = Pipeline([("bp", bandpass(8, 30, sfreq)), ("cov", Covariances("oas")), ("ts", TangentSpace()),
                     ("lr", LogisticRegression(max_iter=2000))])
    return GridSearchCV(pipe, {"lr__C": [0.1, 1.0, 10.0]}, cv=INNER_CV, n_jobs=1)


class TorchClassifier(BaseEstimator, ClassifierMixin):
    """Small trainer shared by EEGNet and UBM fine-tuning: AdamW, early stopping on a 20 % stratified slice of the
    TRAINING data (never the test session). CPU unless MI_DEVICE (e.g. "cuda") is set."""

    def __init__(self, build, epochs=150, lr=1e-3, batch=32, patience=25, seed=0, prep=None, weight_decay=1e-2):
        self.build, self.epochs, self.lr, self.batch, self.patience = build, epochs, lr, batch, patience
        self.seed, self.prep, self.weight_decay = seed, prep, weight_decay

    def _x(self, X):
        import torch
        return torch.as_tensor(self.prep(X) if self.prep else X, dtype=torch.float32)

    def fit(self, X, y):
        import torch
        from sklearn.model_selection import train_test_split
        torch.manual_seed(self.seed)
        dev = self.dev_ = torch.device(os.environ.get("MI_DEVICE", "cpu"))
        # MI_PRECISION (GPU only): fp32 (default) | tf32 (TF32 matmuls/convs) | bf16 (bfloat16 autocast)
        prec = os.environ.get("MI_PRECISION", "fp32")
        torch.backends.cuda.matmul.allow_tf32 = torch.backends.cudnn.allow_tf32 = prec in ("tf32", "bf16")
        self.amp_ = dict(device_type=dev.type, dtype=torch.bfloat16, enabled=(prec == "bf16" and dev.type == "cuda"))
        self.classes_ = np.unique(y)
        yi = np.searchsorted(self.classes_, y)
        Xt = self._x(X).to(dev)
        tr, va = train_test_split(np.arange(len(y)), test_size=0.2, stratify=yi, random_state=self.seed)
        pre = getattr(self, "pre_model_", None)            # set by a cross-subject pre-fine-tune stage
        self.model_ = (pre if pre is not None else self.build(Xt.shape[1], Xt.shape[2], len(self.classes_))).to(dev)
        warm = getattr(self, "warm_epochs", 0)
        opt = torch.optim.AdamW(self._param_groups(self.model_), lr=self.lr, weight_decay=self.weight_decay)
        lossf = torch.nn.CrossEntropyLoss()
        yt = torch.as_tensor(yi).to(dev)
        best, best_state, bad = np.inf, None, 0
        g = torch.Generator().manual_seed(self.seed)
        for ep in range(self.epochs):
            if hasattr(self, "_on_epoch"):
                self._on_epoch(ep, self.model_)
            self.model_.train()
            perm = torch.as_tensor(tr)[torch.randperm(len(tr), generator=g)].to(dev)
            for i in range(0, len(perm), self.batch):
                b = perm[i:i + self.batch]
                opt.zero_grad()
                with torch.autocast(**self.amp_):
                    loss = lossf(self.model_(Xt[b]).float(), yt[b])
                loss.backward()
                opt.step()
            self.model_.eval()
            with torch.no_grad():
                vi = torch.as_tensor(va, device=dev)
                with torch.autocast(**self.amp_):
                    v = sum(lossf(self.model_(Xt[vi[i:i + 64]]).float(), yt[vi[i:i + 64]]).item() * len(vi[i:i + 64])
                            for i in range(0, len(vi), 64)) / len(vi)
            if ep == warm and warm:                      # head-only warmup over: restart the early-stopping clock
                best, bad = np.inf, 0
            if v < best - 1e-4:
                best, bad = v, 0
                best_state = {k: t.detach().clone() for k, t in self.model_.state_dict().items()}
            else:
                bad += 1
                if bad >= self.patience:
                    break
        self.model_.load_state_dict(best_state)
        self.model_.eval()
        return self

    def _param_groups(self, model):
        return [{"params": [p for p in model.parameters() if p.requires_grad], "lr": self.lr}]

    def predict_proba(self, X):
        import torch
        dev = getattr(self, "dev_", torch.device("cpu"))
        x = self._x(X)
        amp = getattr(self, "amp_", dict(device_type="cpu", enabled=False))
        with torch.no_grad(), torch.autocast(**amp):
            bs = 256 if dev.type == "cuda" else 64
            return np.concatenate([torch.softmax(self.model_(x[i:i + bs].to(dev)).float(), -1).cpu().numpy()
                                   for i in range(0, len(x), bs)])

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(1)]


def eegnet(sfreq: float):
    """braindecode EEGNet (v4 layout), input resampled to 128 Hz, 4-40 Hz, scaled to microvolts."""
    from scipy.signal import resample_poly
    from braindecode.models import EEGNet

    sos = butter(4, [4, 40], btype="band", fs=sfreq, output="sos")

    def prep(X):
        X = sosfiltfilt(sos, X, axis=-1) * 1e6
        return resample_poly(X, 128, int(round(sfreq)), axis=-1)

    def build(n_ch, n_t, n_cls):
        return EEGNet(n_chans=n_ch, n_outputs=n_cls, n_times=n_t)

    return TorchClassifier(build, prep=prep)


REGISTRY = {"csp_lda": csp_lda, "riemann": riemann, "eegnet": eegnet}
