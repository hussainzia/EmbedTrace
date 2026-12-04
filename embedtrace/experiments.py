"""Run the v2 experiments and write results/v2/.

    python -m embedtrace.experiments              # full run (test seeds)
    python -m embedtrace.experiments --quick      # small run for CI

Seeds 0-99 per class were used while writing the detectors and rules
(the development set). The reported numbers use seeds 10000 and up, which
were not looked at while tuning.
"""
import argparse
import csv
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from . import model as m
from .simulate import generate, decimate
from .recorders import run_methods, METHODS
from .diagnose import diagnose
from .metrics import summarise, mcnemar_exact
from . import link

TEST_SEED = 10000
DEV_SEED = 0


def _one(job, k=1, budget=64, pre=16, miss_p=0.0, noise='nominal', rearm=True):
    cls, seed = job
    tr = generate(cls, seed, noise)
    obs = decimate(tr.samples, k)
    out = run_methods(obs, k=k, budget=budget, pre=pre, miss_p=miss_p, seed=seed, rearm=rearm)
    onset = min(tr.onsets.values()) if tr.onsets else None
    rows = []
    for method in METHODS:
        r = out[method]
        d = diagnose(r['record'], k)
        lat = None
        if onset is not None and r['trigger_tick'] is not None and r['trigger_tick'] >= onset - 5:
            lat = r['trigger_tick'] - onset
        rows.append(dict(method=method, cls=cls, seed=seed, truth=frozenset(tr.labels),
                         pred=d.labels, bytes=r['bytes'], alloc=r['alloc'], latency=lat))
    return rows


def run(n_per_class, seed0=TEST_SEED, workers=None, **kw):
    jobs = [(c, seed0 + i) for c in m.CLASSES for i in range(n_per_class)]
    rows = []
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count()) as ex:
        for part in ex.map(partial(_one, **kw), jobs, chunksize=16):
            rows.extend(part)
    return rows


def by_method(rows):
    return {meth: summarise([r for r in rows if r['method'] == meth]) for meth in METHODS}


def paired_tests(rows, ref='event_triggered'):
    key = lambda r: (r['cls'], r['seed'])
    ok = {}
    for r in rows:
        ok.setdefault(r['method'], {})[key(r)] = r['truth'] == r['pred']
    tests = {}
    for meth in METHODS:
        if meth == ref:
            continue
        b = sum(1 for k_ in ok[ref] if ok[ref][k_] and not ok[meth][k_])
        c = sum(1 for k_ in ok[ref] if not ok[ref][k_] and ok[meth][k_])
        tests[meth] = dict(ref_only_correct=b, other_only_correct=c, p_value=mcnemar_exact(b, c))
    return tests


def per_class(rows):
    out = {}
    for meth in METHODS:
        out[meth] = {}
        for cls in m.CLASSES:
            rr = [r for r in rows if r['method'] == meth and r['cls'] == cls]
            out[meth][cls] = sum(r['truth'] == r['pred'] for r in rr) / len(rr)
    return out


def _slim(summary):
    return {k: v for k, v in summary.items() if k != 'per_label'}


def write_trials(rows, path):
    with open(path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['method', 'class', 'seed', 'truth', 'prediction', 'correct', 'bytes', 'latency_ms'])
        for r in rows:
            w.writerow([r['method'], r['cls'], r['seed'], '+'.join(sorted(r['truth'])) or 'healthy',
                        '+'.join(sorted(r['pred'])) or 'none', int(r['truth'] == r['pred']),
                        r['bytes'], '' if r['latency'] is None else r['latency']])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--trials-per-class', type=int, default=500)
    p.add_argument('--sweep-trials', type=int, default=200)
    p.add_argument('--quick', action='store_true', help='20 trials per class, small sweeps')
    p.add_argument('--dev', action='store_true', help='use development seeds instead of test seeds')
    p.add_argument('--out', type=Path, default=Path('results/v2'))
    a = p.parse_args(argv)
    if a.quick:
        a.trials_per_class, a.sweep_trials = 20, 10
    seed0 = DEV_SEED if a.dev else TEST_SEED
    a.out.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    res = dict(config=dict(trials_per_class=a.trials_per_class, sweep_trials=a.sweep_trials,
                           seed_start=seed0, classes=list(m.CLASSES), budget=64, pre=16,
                           tick_hz=m.TICK_HZ, trace_ticks=m.TRACE_TICKS, noise='nominal',
                           note='synthetic data only; no hardware measurements'))

    print('main experiment ...', flush=True)
    rows = run(a.trials_per_class, seed0)
    write_trials(rows, a.out / 'trials.csv')
    res['main'] = {k: _slim(v) for k, v in by_method(rows).items()}
    res['main_per_label'] = {k: v['per_label'] for k, v in by_method(rows).items()}
    res['main_per_class'] = per_class(rows)
    res['mcnemar_vs_event_triggered'] = paired_tests(rows)

    n = a.sweep_trials
    sweeps = {}
    print('buffer size sweep ...', flush=True)
    sweeps['buffer'] = {}
    for b in (8, 16, 32, 64, 128, 256):
        pre = round(b * 0.25)
        sweeps['buffer'][b] = {k: _slim(v) for k, v in by_method(run(n, seed0, budget=b, pre=min(pre, b - 1))).items()}
    print('pre-trigger fraction sweep ...', flush=True)
    sweeps['pre_fraction'] = {}
    for frac in (0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.9):
        rr = run(n, seed0, pre=min(63, round(64 * frac)))
        sweeps['pre_fraction'][frac] = _slim(by_method(rr)['event_triggered'])
    print('sampling rate sweep ...', flush=True)
    sweeps['sampling'] = {}
    for k in (1, 2, 4, 8):
        sweeps['sampling'][m.TICK_HZ // k] = {key: _slim(v) for key, v in by_method(run(n, seed0, k=k)).items()}
    print('noise sweep ...', flush=True)
    sweeps['noise'] = {}
    for nz in m.NOISE:
        sweeps['noise'][nz] = {key: _slim(v) for key, v in by_method(run(n, seed0, noise=nz)).items()}
    print('missed trigger sweep ...', flush=True)
    sweeps['missed'] = {}
    for mp in (0.0, 0.1, 0.2, 0.4, 0.6):
        sweeps['missed'][mp] = {key: _slim(v) for key, v in by_method(run(n, seed0, miss_p=mp)).items()}
    print('re-arm ablation ...', flush=True)
    sweeps['rearm_ablation'] = {}
    for nz in ('nominal', 'severe'):
        sweeps['rearm_ablation'][nz] = {
            'with_rearm': _slim(by_method(run(n, seed0, noise=nz))['event_triggered']),
            'without_rearm': _slim(by_method(run(n, seed0, noise=nz, rearm=False))['event_triggered']),
        }
    res['sweeps'] = sweeps

    print('link reliability ...', flush=True)
    res['link'] = link.experiment(dumps=200 if a.quick else 2000)
    res['runtime_s'] = round(time.time() - t_start, 1)
    (a.out / 'results.json').write_text(json.dumps(res, indent=2, default=list) + '\n')
    for meth, s in res['main'].items():
        print(f"{meth:18s} exact={s['exact_match']:.3f} f1={s['macro_f1']:.3f} "
              f"det={s['detection_rate']:.3f} fa={s['false_alarm_rate']:.3f} bytes={s['bytes_allocated']}")
    print(f"done in {res['runtime_s']} s -> {a.out}")


if __name__ == '__main__':
    main()
