"""Scoring helpers: multi-label metrics, Wilson intervals, McNemar test.

A trial is scored as a set of predicted labels against a set of true
labels (empty set = healthy, two labels for a simultaneous fault).
"""
from math import comb, sqrt

from .model import FAULTS


def wilson(successes, n, z=1.96):
    """95 % Wilson score interval for a proportion."""
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value. b and c are the discordant counts
    (A right / B wrong, and A wrong / B right)."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(0, min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def label_scores(truths, preds, labels=FAULTS):
    """Per-label precision, recall and F1 (one-vs-rest over trials)."""
    out = {}
    for lab in labels:
        tp = sum(1 for t, p in zip(truths, preds) if lab in t and lab in p)
        fp = sum(1 for t, p in zip(truths, preds) if lab not in t and lab in p)
        fn = sum(1 for t, p in zip(truths, preds) if lab in t and lab not in p)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        out[lab] = dict(tp=tp, fp=fp, fn=fn, precision=prec, recall=rec, f1=f1)
    return out


def summarise(rows):
    """rows: dicts with truth (frozenset), pred (frozenset), bytes, alloc,
    latency (int or None). Returns one summary dict."""
    n = len(rows)
    truths = [r['truth'] for r in rows]
    preds = [r['pred'] for r in rows]
    exact = sum(1 for t, p in zip(truths, preds) if t == p)
    faulty = [r for r in rows if r['truth']]
    healthy = [r for r in rows if not r['truth']]
    detected = sum(1 for r in faulty if r['pred'])
    false_alarm = sum(1 for r in healthy if r['pred'])
    per = label_scores(truths, preds)
    macro_p = sum(v['precision'] for v in per.values()) / len(per)
    macro_r = sum(v['recall'] for v in per.values()) / len(per)
    macro_f1 = sum(v['f1'] for v in per.values()) / len(per)
    lats = sorted(r['latency'] for r in rows if r.get('latency') is not None)

    def pct(q):
        if not lats:
            return None
        return lats[min(len(lats) - 1, int(q * (len(lats) - 1) + 0.5))]

    lo, hi = wilson(exact, n)
    return dict(
        trials=n,
        exact_match=exact / n, exact_ci=[lo, hi],
        detection_rate=detected / len(faulty) if faulty else None,
        false_alarm_rate=false_alarm / len(healthy) if healthy else None,
        macro_precision=macro_p, macro_recall=macro_r, macro_f1=macro_f1,
        bytes_allocated=max(r['alloc'] for r in rows),
        bytes_used_mean=sum(r['bytes'] for r in rows) / n,
        latency_median=pct(0.5), latency_p95=pct(0.95), latency_n=len(lats),
        per_label=per,
    )
