#!/usr/bin/env python3
"""Phase-1 runner: python -I run.py --dataset BNCI2014001 --pipeline riemann --channels all [--subjects 1 2]
Per subject: session split (earlier -> train, last -> test), fit, then on the test session:
  accuracy (whole trial window), detection delay (streamed sliding windows from the cue), false presses/min on
  rest (inter-trial / resting-run data streamed through the same detector).
Appends one JSON line per (dataset, subject, pipeline, channels) to results/phase1.jsonl; skips finished keys (--resume
is the default; long runs survive interrupts)."""
from __future__ import annotations

import argparse, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np  # noqa: E402
from common import channel_subset, session_split, false_presses_per_min, detection_delay  # noqa: E402
from pipelines import REGISTRY  # noqa: E402

RESULTS = Path(os.environ.get("MI_RESULTS", HERE.parent / "results" / "phase1.jsonl"))
# detector settings used for delay / false presses (the service makes them adjustable)
STEP_S, HOLD_S, COOLDOWN_S = 0.125, 0.25, 1.0
# PhysioNet MI has 109 subjects; x 24 configs that is ~a day of CPU. Phase 1 uses the first 30 (pass --subjects for more).
DEFAULT_SUBJECTS = {"PhysionetMI": list(range(1, 31))}


def make_dataset(name):
    if name == "SynthMI":
        from synth import SynthMI
        return SynthMI()
    import moabb.datasets as D
    return getattr(D, name)()


PARADIGM = {"csp_lda": {}, "riemann": {}, "eegnet": {"fmin": 4.0, "fmax": 40.0, "resample": 128.0}}


def load(dataset: str, subject: int, para_kw: dict):
    """MOABB epochs for left/right-hand imagery (filtered on the continuous data, then epoched) + the raws for rest
    streaming. Data never leaves the box."""
    import moabb.datasets as D
    from moabb.paradigms import LeftRightImagery
    ds = make_dataset(dataset)
    if dataset == "PhysionetMI":
        ds = D.PhysionetMI(imagined=True, executed=False)
    para = LeftRightImagery(**para_kw)
    epochs, y, meta = para.get_data(ds, subjects=[subject], return_epochs=True)
    X, sfreq = epochs.get_data(copy=True), epochs.info["sfreq"]
    # one session per recording day; PhysionetMI has one session -> its runs are the time order
    by_run = dataset == "PhysionetMI"
    sessions = (meta["session"].astype(str) + ("_" + meta["run"].astype(str) if by_run else "")).values
    raws = ds.get_data([subject])[subject]
    return X, y, sessions, sfreq, epochs.ch_names, raws, ds.interval, by_run, tuple(para.filters[0])


def rest_segments(raws, keep_sessions, by_run, ch_names, sfreq, interval, band, window=2.0):
    """Continuous data of `keep_sessions` with every motor-imagery trial cut out: from 0.5 s before the imagery starts
    (event + interval[0]) to 1.5 s after it ends (event + interval[1]). What's left - fixation, breaks, and periods
    the dataset itself labels as rest (PhysioNet "T0") - is time when no command was intended. Stretches shorter than
    one decision window + 0.5 s are dropped. Filtered like the epochs (same band, then resampled).
    (v1 masked every annotation incl. T0 and needed >= 4 s gaps: BNCI2014_001 then had 0 rest minutes.)"""
    import mne
    out, min_len = [], int((window + 0.5) * sfreq)
    for sess, runs in raws.items():
        for run, raw in runs.items():
            if (f"{sess}_{run}" if by_run else str(sess)) not in keep_sessions:
                continue
            raw = raw.copy().load_data()
            if raw.annotations:
                ev, ids = mne.events_from_annotations(raw, verbose=False)
                rest_codes = [c for d, c in ids.items() if d.lower() in ("t0", "rest")]
                ev = ev[~np.isin(ev[:, 2], rest_codes)]
            else:
                stim = [c for c, t in zip(raw.ch_names, raw.get_channel_types()) if t == "stim"]
                ev = mne.find_events(raw, stim_channel=stim, verbose=False) if stim else np.zeros((0, 3), int)
            sf0, first = raw.info["sfreq"], raw.first_samp
            raw.pick(ch_names).filter(band[0], band[1], verbose=False).resample(sfreq, verbose=False)
            data = raw.get_data()
            mask = np.ones(data.shape[1], bool)
            for s0 in ev[:, 0] - first:
                s = int(round(s0 * sfreq / sf0))
                mask[max(0, s + int((interval[0] - 0.5) * sfreq)): s + int((interval[1] + 1.5) * sfreq)] = False
            idx = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
            for a, b in zip(idx[::2], idx[1::2]):
                if b - a >= min_len:
                    out.append(data[:, a:b])
    return out


def stream_scores(clf, seg, win, step):
    """Max class probability for each sliding window over a continuous segment."""
    starts = range(0, seg.shape[1] - win + 1, step)
    W = np.stack([seg[:, s:s + win] for s in starts])
    return clf.predict_proba(W)


def ea_matrix(segs):
    """Euclidean alignment: R^-1/2 of the mean spatial covariance of a session's segments (channels x time)."""
    R = np.mean([s @ s.T / s.shape[1] for s in segs], axis=0)
    w, V = np.linalg.eigh(R)
    return (V * (1.0 / np.sqrt(np.maximum(w, w.max() * 1e-8)))) @ V.T


def ea_apply(X, W):
    return np.einsum("ij,njt->nit", W, X)


def train_set(sp, raws, by_run, names, sfreq, interval, band, a, win, W_tr=None):
    """Training windows: the first `window` s after each cue (as at test time), plus with --rest-class a "do nothing"
    class from the TRAINING sessions' rest time, balanced to one class size."""
    Xtr, ytr = sp.X_train[..., :win], sp.y_train
    if a.rest_class:
        segs = rest_segments(raws, set(sp.sessions_train), by_run, names, sfreq, interval, band, a.window)
        if W_tr is not None:
            segs = [W_tr @ seg for seg in segs]
        chunks = [seg[:, i:i + win] for seg in segs for i in range(0, seg.shape[1] - win + 1, win)]
        per_class = int(np.max(np.unique(ytr, return_counts=True)[1]))
        rng = np.random.default_rng(0)
        chunks = [chunks[i] for i in rng.permutation(len(chunks))[:per_class]]
        if chunks:
            Xtr = np.concatenate([Xtr, np.stack(chunks)])
            ytr = np.concatenate([ytr.astype(str), np.full(len(chunks), "rest")])
    return Xtr, ytr


def other_subjects(a, subj, para_kw, chs, pick, names, win, align, clf):
    """Cross-subject stage: every OTHER subject's data (all their sessions), same channels/classes, each subject
    robust-scaled by its own statistics (as UBM's pretraining scales per recording). Target subject never included."""
    import ubm
    Xs, ys = [], []
    for o in make_dataset(a.dataset).subject_list:
        if o == subj:
            continue
        X, y, sessions, sfreq, chs_o, raws, interval, by_run, band = load(a.dataset, o, para_kw)
        assert chs_o == chs, "channel layout differs between subjects"
        sp = session_split(X[:, pick], y, sessions)
        # use ALL of the other subject's sessions for training
        sp.X_train = np.concatenate([sp.X_train, sp.X_test]); sp.y_train = np.concatenate([sp.y_train, sp.y_test])
        sp.sessions_train = list(sp.sessions_train) + list(sp.sessions_test)
        W = ea_matrix(list(sp.X_train)) if align == "ea" else None
        if W is not None:
            sp.X_train = ea_apply(sp.X_train, W)
        Xo, yo = train_set(sp, raws, by_run, names, sfreq, interval, band, a, win, W)
        Xs.append(ubm._Scale().fit(Xo)(Xo)); ys.append(np.asarray(yo).astype(str))
        print(f"  xsubj: +subject {o}: {len(yo)} windows", flush=True)
    return np.concatenate(Xs), np.concatenate(ys)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--pipeline", required=True, choices=sorted(REGISTRY) + ["ubm_frozen", "ubm_ft", "ubm_ft2"])
    ap.add_argument("--channels", default="all", choices=["all", "16", "8"])
    ap.add_argument("--subjects", type=int, nargs="*")
    ap.add_argument("--window", type=float, default=2.0, help="decision window (s) for streaming metrics")
    ap.add_argument("--threshold", type=float, default=0.8)
    ap.add_argument("--rest-class", action="store_true", help="train a 3rd 'do nothing' class on rest time")
    a = ap.parse_args()
    import ubm   # light: torch/UBM load lazily
    REGISTRY.update(ubm.REGISTRY)
    subjects = a.subjects or DEFAULT_SUBJECTS.get(a.dataset) or make_dataset(a.dataset).subject_list
    # MI_TAG labels an experiment variant in the results (e.g. "|head=chan"); MI_ALIGN=ea: Euclidean alignment per
    # session; MI_XSUBJ=1 (ubm_ft2): fine-tune on the dataset's OTHER subjects first, then on the target subject
    name = a.pipeline + ("+rest" if a.rest_class else "") + os.environ.get("MI_TAG", "")
    align, xsubj = os.environ.get("MI_ALIGN", ""), os.environ.get("MI_XSUBJ") == "1"
    para_kw = ubm.PARADIGM if a.pipeline.startswith("ubm") else PARADIGM[a.pipeline]
    done = set()
    if RESULTS.exists():
        for line in RESULTS.read_text().splitlines():
            r = json.loads(line)
            if "pipeline" in r:
                done.add((r["dataset"], r["subject"], r["pipeline"], r["channels"], r["window"]))
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    for subj in subjects:
        if (a.dataset, subj, name, a.channels, a.window) in done:
            continue
        X, y, sessions, sfreq, chs, raws, interval, by_run, band = load(a.dataset, subj, para_kw)
        try:
            pick = channel_subset(chs, a.channels)
        except ValueError as e:
            print(json.dumps({"dataset": a.dataset, "subject": subj, "channels": a.channels, "n/a": str(e)}))
            continue
        names = [chs[i] for i in pick]
        sp = session_split(X[:, pick], y, sessions)
        win, step = int(round(a.window * sfreq)), int(round(STEP_S * sfreq))
        W_tr = W_te = None
        if align == "ea":
            # reference covariance per session from data available BEFORE use: training session = its labelled
            # calibration trials; test session = its own rest time only (no test trials, no labels)
            W_tr = ea_matrix(list(sp.X_train))
            rest_te = rest_segments(raws, set(sp.sessions_test), by_run, names, sfreq, interval, band, a.window)
            W_te = ea_matrix(rest_te) if rest_te else None
            if W_te is None:
                print(json.dumps({"dataset": a.dataset, "subject": subj, "n/a": "ea: no test-session rest"}))
                continue
            sp.X_train = ea_apply(sp.X_train, W_tr)
            sp.X_test = ea_apply(sp.X_test, W_te)
        Xtr, ytr = train_set(sp, raws, by_run, names, sfreq, interval, band, a, win, W_tr)
        t0 = time.time()
        clf = REGISTRY[a.pipeline](sfreq, names) if a.pipeline.startswith("ubm") else REGISTRY[a.pipeline](sfreq)
        if xsubj:
            X_pre, y_pre = other_subjects(a, subj, para_kw, chs, pick, names, win, align, clf)
            clf.fit(Xtr, ytr, X_pre, y_pre)
        else:
            clf.fit(Xtr, ytr)
        fit_s = time.time() - t0
        cmd = np.array([c != "rest" for c in clf.classes_])
        cmd_cls = clf.classes_[cmd]

        def press_scores(P):   # (confidence of the best COMMAND class, which class)
            Pc = P[:, cmd]
            return Pc.max(1), cmd_cls[Pc.argmax(1)]

        conf, pred = press_scores(clf.predict_proba(sp.X_test[..., :win]))
        acc = float((pred == sp.y_test).mean())
        delays = []
        # stream each test trial from the cue - all trials' sliding windows scored in ONE batched call
        starts = range(0, sp.X_test.shape[2] - win + 1, step)
        allw = np.stack([xt[:, s:s + win] for xt in sp.X_test for s in starts])
        P_all = clf.predict_proba(allw).reshape(len(sp.X_test), len(starts), -1)
        for P_t, yt in zip(P_all, sp.y_test):
            c, p = press_scores(P_t)
            delays.append(detection_delay(c, p == yt, STEP_S, a.threshold, HOLD_S, a.window))
        rest = rest_segments(raws, set(sp.sessions_test), by_run, names, sfreq, interval, band, a.window)
        if W_te is not None:
            rest = [W_te @ seg for seg in rest]
        fp, rest_min = float("nan"), 0.0
        if rest:
            Ws = [np.stack([seg[:, s:s + win] for s in range(0, seg.shape[1] - win + 1, step)]) for seg in rest]
            P_rest = clf.predict_proba(np.concatenate(Ws))       # one batched call over all rest windows
            scores = press_scores(P_rest)[0]
            fp = false_presses_per_min(scores, STEP_S, a.threshold, HOLD_S, COOLDOWN_S)
            rest_min = len(scores) * STEP_S / 60
        d = np.array(delays, float)
        rec = {"dataset": a.dataset, "subject": subj, "pipeline": name, "channels": a.channels,
               "n_channels": len(pick), "window": a.window, "threshold": a.threshold, "sfreq": sfreq,
               "train_sessions": sp.sessions_train, "test_sessions": sp.sessions_test,
               "n_train": int(len(ytr)), "n_test": int(len(sp.y_test)), "accuracy": acc,
               "delay_median_s": float(np.nanmedian(d)) if np.isfinite(d).any() else None,
               "pressed_correct_frac": float(np.isfinite(d).mean()),
               "false_presses_per_min_rest": fp, "rest_minutes": rest_min, "fit_s": fit_s}
        print(json.dumps(rec), flush=True)
        with RESULTS.open("a") as f:
            f.write(json.dumps(rec) + "\n")

if __name__ == "__main__":
    main()
