"""Speech recognition (faster-whisper) + speaker diarization."""
import os
import threading

import numpy as np

_model = None
_lock = threading.Lock()

MIXED_PROMPT = ("This is a meeting held in a mix of Hindi, Marathi and English. "
                "नमस्कार, आजची मीटिंग सुरू करूया. चलिए, meeting शुरू करते हैं. Let's begin the meeting.")


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            size = os.environ.get("WHISPER_MODEL", "small")
            device = os.environ.get("WHISPER_DEVICE", "cpu")
            compute = "float16" if device == "cuda" else "int8"
            _model = WhisperModel(size, device=device, compute_type=compute)
        return _model


def transcribe(path: str, language: str = "auto"):
    """Returns (segments[{start,end,text}], detected_language, duration)."""
    model = _get_model()
    kw = dict(vad_filter=True, beam_size=5)
    if language in ("en", "hi", "mr"):
        kw["language"] = language
    elif language == "mixed":
        kw["initial_prompt"] = MIXED_PROMPT      # language auto-detected, Devanagari/Latin bias via prompt
    segs, info = model.transcribe(path, **kw)
    out = [{"start": float(s.start), "end": float(s.end), "text": s.text.strip()} for s in segs if s.text.strip()]
    return out, info.language, float(info.duration)


# ----------------------------------------------------------------- diarization
def _pyannote_labels(path, segments):
    token = os.environ.get("HF_TOKEN")
    if not token:
        return None
    try:
        from pyannote.audio import Pipeline
    except Exception:
        return None
    try:
        pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
        dia = pipe(path)
        turns = [(t.start, t.end, spk) for t, _, spk in dia.itertracks(yield_label=True)]
        names, labels = {}, []
        for s in segments:
            best, best_ov = None, 0
            for a, b, spk in turns:
                ov = min(b, s["end"]) - max(a, s["start"])
                if ov > best_ov:
                    best, best_ov = spk, ov
            if best is None:
                labels.append(None)
            else:
                labels.append(names.setdefault(best, f"Speaker {len(names) + 1}"))
        return labels
    except Exception:
        return None


def _mel_filterbank(n_filters, n_fft, sr):
    def hz2mel(f): return 2595 * np.log10(1 + f / 700)
    def mel2hz(m): return 700 * (10 ** (m / 2595) - 1)
    pts = mel2hz(np.linspace(hz2mel(80), hz2mel(sr / 2), n_filters + 2))
    bins = np.floor((n_fft + 1) * pts / sr).astype(int)
    fb = np.zeros((n_filters, n_fft // 2 + 1))
    for i in range(1, n_filters + 1):
        l, c, r = bins[i - 1], bins[i], bins[i + 1]
        for k in range(l, c):
            fb[i - 1, k] = (k - l) / max(1, c - l)
        for k in range(c, r):
            fb[i - 1, k] = (r - k) / max(1, r - c)
    return fb


def _mfcc_vector(x, sr=16000, n_mfcc=20):
    """Mean+std of MFCCs plus coarse pitch statistics for one audio chunk."""
    if len(x) < 400:
        return None
    n_fft, hop = 512, 160
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    n = 1 + (len(x) - n_fft) // hop
    if n < 3:
        return None
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hamming(n_fft)
    power = np.abs(np.fft.rfft(frames, n_fft)) ** 2 / n_fft
    energy = power.sum(1)
    keep = energy > np.percentile(energy, 35)            # voiced / louder frames only
    if keep.sum() < 3:
        keep[:] = True
    mel = np.log(power[keep] @ _mel_filterbank(40, n_fft, sr).T + 1e-10)
    k = np.arange(40)
    dct = np.cos(np.pi / 40 * (k[None, :] + 0.5) * np.arange(n_mfcc)[:, None])
    mfcc = mel @ dct.T
    return np.concatenate([mfcc.mean(0)[1:], mfcc.std(0)[1:]])


def _agglomerative(X, k):
    clusters = [[i] for i in range(len(X))]
    D = np.linalg.norm(X[:, None] - X[None], axis=2)
    while len(clusters) > k:
        best, pair = 1e18, None
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                d = D[np.ix_(clusters[i], clusters[j])].mean()
                if d < best:
                    best, pair = d, (i, j)
        i, j = pair
        clusters[i] += clusters[j]
        del clusters[j]
    lab = np.zeros(len(X), dtype=int)
    for ci, c in enumerate(clusters):
        lab[c] = ci
    return lab


def _silhouette(X, lab):
    D = np.linalg.norm(X[:, None] - X[None], axis=2)
    sc = []
    for i in range(len(X)):
        same = (lab == lab[i])
        if same.sum() < 2:
            sc.append(0)
            continue
        a = D[i, same].sum() / (same.sum() - 1)
        b = min(D[i, lab == c].mean() for c in set(lab) if c != lab[i])
        sc.append((b - a) / max(a, b, 1e-9))
    return float(np.mean(sc))


def _acoustic_labels(path, segments, num_speakers=None, max_speakers=6):
    from faster_whisper.audio import decode_audio
    audio = decode_audio(path, sampling_rate=16000)
    vecs, ok = [], []
    for i, s in enumerate(segments):
        a, b = int(s["start"] * 16000), int(s["end"] * 16000)
        v = _mfcc_vector(audio[a:b])
        if v is not None and (b - a) > 16000 * 0.8:     # need ~0.8s for a stable voice print
            vecs.append(v)
            ok.append(i)
    if len(vecs) < 2:
        return ["Speaker 1"] * len(segments)
    X = np.array(vecs)
    X = (X - X.mean(0)) / (X.std(0) + 1e-8)
    if num_speakers and num_speakers > 1:
        k = min(num_speakers, len(X))
        lab = _agglomerative(X, k)
    else:
        best_k, best_s, best_lab = 1, 0.17, None        # require clear separation to split speakers
        for k in range(2, min(max_speakers, len(X) - 1) + 1):
            lab_k = _agglomerative(X, k)
            if min(np.bincount(lab_k)) < 2:
                continue
            s = _silhouette(X, lab_k)
            if s > best_s:
                best_k, best_s, best_lab = k, s, lab_k
        lab = best_lab if best_lab is not None else np.zeros(len(X), dtype=int)
    # nearest labelled neighbour for short segments
    out = [None] * len(segments)
    for pos, i in enumerate(ok):
        out[i] = f"Speaker {int(lab[pos]) + 1}"
    last = next((x for x in out if x), "Speaker 1")
    for i in range(len(out)):
        if out[i] is None:
            out[i] = last
        else:
            last = out[i]
    # renumber in order of first appearance
    order = {}
    for x in out:
        order.setdefault(x, f"Speaker {len(order) + 1}")
    return [order[x] for x in out]


def diarize(path, segments, num_speakers=None):
    """Return list of speaker labels aligned with `segments`. Never raises."""
    if not segments:
        return []
    labels = _pyannote_labels(path, segments)
    if labels and all(labels):
        return labels
    try:
        return _acoustic_labels(path, segments, num_speakers)
    except Exception:
        return ["Speaker 1"] * len(segments)
