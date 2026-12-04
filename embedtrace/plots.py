"""Figures for results/v2/figures from results/v2/results.json.

    python -m embedtrace.plots

Colours: one fixed colour per method everywhere (never by rank); the
continuous logger is drawn as a grey reference because it is the upper
bound, not a competitor with the same memory budget.
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

from . import model as m  # noqa: E402
from .recorders import METHOD_LABELS, run_methods  # noqa: E402
from .simulate import generate  # noqa: E402

COLOR = {
    'event_triggered': '#257de0',
    'periodic_latched': '#f47230',
    'event_only': '#00b894',
    'periodic_raw': '#f2a600',
    'continuous': '#666666',
}
INK, MUTED, GRID = '#191919', '#666666', '#e6e6e6'
BUDGETED = ('event_triggered', 'periodic_latched', 'event_only', 'periodic_raw')

plt.rcParams.update({
    'font.size': 10, 'axes.edgecolor': MUTED, 'axes.labelcolor': INK, 'xtick.color': MUTED,
    'ytick.color': MUTED, 'axes.spines.top': False, 'axes.spines.right': False,
    'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': 0.8, 'axes.axisbelow': True,
    'legend.frameon': False, 'figure.dpi': 110, 'savefig.dpi': 160, 'savefig.bbox': 'tight',
    'lines.linewidth': 2, 'lines.markersize': 6,
})


def _line_sweep(ax, xs, series, key, xlabel, ylabel, logx=False, reference=True):
    for meth in BUDGETED:
        ys = [series[x][meth][key] for x in xs]
        ax.plot(range(len(xs)) if not logx else xs, ys, marker='o', color=COLOR[meth],
                label=METHOD_LABELS[meth])
    if reference:
        ys = [series[x]['continuous'][key] for x in xs]
        ax.plot(range(len(xs)) if not logx else xs, ys, ls='--', color=COLOR['continuous'],
                label=METHOD_LABELS['continuous'] + ' (reference)')
    if not logx:
        ax.set_xticks(range(len(xs)))
        ax.set_xticklabels([str(x) for x in xs])
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)


def fig_main(res, out):
    main = res['main']
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), gridspec_kw=dict(width_ratios=[1.3, 1]))
    order = ['continuous', 'event_triggered', 'periodic_latched', 'event_only', 'periodic_raw']
    ys = range(len(order))[::-1]
    for y, meth in zip(ys, order):
        s = main[meth]
        lo, hi = s['exact_ci']
        a1.barh(y, s['exact_match'], color=COLOR[meth], height=0.6)
        a1.errorbar(s['exact_match'], y, xerr=[[s['exact_match'] - lo], [hi - s['exact_match']]],
                    color=INK, capsize=3, lw=1)
        a1.text(hi + 0.015, y, f"{s['exact_match']:.1%}", va='center', color=INK, fontsize=9)
        a2.barh(y, s['bytes_allocated'], color=COLOR[meth], height=0.6)
        a2.text(s['bytes_allocated'] * 1.15, y, f"{s['bytes_allocated']:,} B", va='center', color=INK, fontsize=9)
    a1.set_yticks(list(ys))
    a1.set_yticklabels([METHOD_LABELS[x] for x in order])
    a1.set_xlim(0, 1.12)
    a1.set_xlabel('Exact-match diagnosis accuracy (95 % Wilson CI)')
    a2.set_xscale('log')
    a2.set_xlim(100, 60000)
    a2.set_yticks([])
    a2.set_xlabel('Recorder RAM per run (bytes, log scale)')
    n = res['config']['trials_per_class'] * len(res['config']['classes'])
    fig.suptitle(f'Accuracy against memory, {n:,} synthetic runs (test seeds)', x=0.02, ha='left', color=INK)
    fig.savefig(out / 'main_comparison.png')
    plt.close(fig)


def fig_per_class(res, out):
    pc = res['main_per_class']
    classes = res['config']['classes']
    order = ['continuous', 'event_triggered', 'periodic_latched', 'event_only', 'periodic_raw']
    data = [[pc[meth][c] for meth in order] for c in classes]
    fig, ax = plt.subplots(figsize=(8.2, 5.2))
    im = ax.imshow(data, cmap='Blues', vmin=0, vmax=1, aspect='auto')
    ax.grid(False)
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels([METHOD_LABELS[x].replace(' (', '\n(') for x in order], fontsize=8.5)
    ax.set_yticks(range(len(classes)))
    ax.set_yticklabels([c.replace('_', ' ') for c in classes])
    for i, row in enumerate(data):
        for j, v in enumerate(row):
            ax.text(j, i, f'{v:.2f}', ha='center', va='center', fontsize=8.5,
                    color='white' if v > 0.6 else INK)
    fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02, label='exact-match accuracy')
    ax.set_title('Accuracy by fault class', loc='left', color=INK)
    fig.savefig(out / 'per_class.png')
    plt.close(fig)


def fig_sweeps(res, out):
    sw = res['sweeps']
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.4))
    b = sorted(sw['buffer'], key=int)
    _line_sweep(axes[0, 0], b, sw['buffer'], 'exact_match', 'buffer size (samples, 8 B each)', 'exact-match accuracy')
    axes[0, 0].set_title('Buffer size (pre-trigger = 25 %)', loc='left', color=INK)
    fs = sorted(sw['sampling'], key=lambda x: -int(x))
    _line_sweep(axes[0, 1], fs, sw['sampling'], 'exact_match', 'observer sampling rate (Hz)', 'exact-match accuracy')
    axes[0, 1].set_title('Sampling rate (64-sample budget)', loc='left', color=INK)
    nz = list(m.NOISE)
    _line_sweep(axes[1, 0], nz, sw['noise'], 'false_alarm_rate', 'background noise preset', 'false-alarm rate (healthy runs)')
    axes[1, 0].set_title('False alarms under noise', loc='left', color=INK)
    mp = sorted(sw['missed'], key=float)
    _line_sweep(axes[1, 1], mp, sw['missed'], 'exact_match', 'probability each trigger is missed', 'exact-match accuracy')
    axes[1, 1].set_title('Missed triggers', loc='left', color=INK)
    for ax in axes.flat:
        if ax is not axes[1, 0]:
            ax.set_ylim(0, 1.02)
    h, lab = axes[0, 0].get_legend_handles_labels()
    fig.legend(h, lab, loc='lower center', ncol=5, fontsize=9, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(out / 'sweeps.png')
    plt.close(fig)


def fig_pre(res, out):
    pre = res['sweeps']['pre_fraction']
    xs = sorted(pre, key=float)
    fig, ax = plt.subplots(figsize=(5.6, 3.3))
    ax.plot([float(x) for x in xs], [pre[x]['exact_match'] for x in xs], marker='o', color=COLOR['event_triggered'])
    ax.set_xlabel('share of the 64-sample window kept before the trigger')
    ax.set_ylabel('exact-match accuracy')
    ax.set_title('Pre/post split of the ring buffer', loc='left', color=INK)
    fig.savefig(out / 'pre_fraction.png')
    plt.close(fig)


def fig_link(res, out):
    sch = res['link']['schemes']
    names = {'none': 'no check (8N1)', 'parity': 'parity per byte (8E1) + ARQ', 'crc16': 'CRC-16 per frame + ARQ'}
    colors = {'crc16': '#257de0', 'parity': '#f47230', 'none': '#00b894'}
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6))
    for s in ('crc16', 'parity', 'none'):
        bers = sorted(sch[s], key=float)
        x = [float(b) for b in bers]
        a1.plot(x, [sch[s][b]['delivered_correct'] for b in bers], marker='o', color=colors[s], label=names[s])
        a2.plot(x, [sch[s][b]['accepted_corrupt'] for b in bers], marker='s' if s == 'crc16' else 'o',
                color=colors[s], label=names[s], zorder=3 if s == 'crc16' else 2)
    for ax in (a1, a2):
        ax.set_xscale('log')
        ax.set_xlabel('bit error rate on the dump link')
    a1.set_ylabel('snapshots delivered intact')
    a2.set_ylabel('snapshots accepted but corrupted')
    a1.set_ylim(0, 1.02)
    a2.set_ylim(0, 1.02)
    a1.legend(fontsize=8.5, loc='lower left')
    crc_bad = sum(v['accepted_corrupt'] for v in sch['crc16'].values())
    total = res['link']['dumps'] * len(sch['crc16'])
    a2.text(1.2e-5, 0.55, f'CRC-16: {round(crc_bad * res["link"]["dumps"])} of {total:,} snapshots\n'
                          'accepted corrupted (blue squares at 0)', color='#257de0', fontsize=8.5)
    fig.suptitle(f"Sending a 512-byte snapshot ({res['link']['dumps']:,} trials per point)", x=0.02, ha='left', color=INK)
    fig.tight_layout()
    fig.savefig(out / 'link_reliability.png')
    plt.close(fig)


def fig_example(out, cls='power_dip', seed=10004):
    tr = generate(cls, seed, detail=True)
    run = run_methods(tr.samples)
    win = run['event_triggered']['record']
    t0, t1 = win[0].tick - 60, win[-1].tick + 60
    ss = [s for s in tr.samples if t0 <= s.tick <= t1]
    t = [s.tick for s in ss]
    fig, axes = plt.subplots(4, 1, figsize=(10, 5.6), sharex=True,
                             gridspec_kw=dict(height_ratios=[2.2, 0.7, 0.7, 0.9]))
    axes[0].plot(t, [s.volts for s in ss], color='#257de0', lw=1.4)
    axes[0].axhline(m.V_LOW, color='#ec4647', lw=1, ls='--')
    axes[0].text(t[0], m.V_LOW - 0.08, '3.00 V trip', color='#ec4647', fontsize=8)
    axes[0].set_ylabel('supply (V)')
    for ax, bit, name in ((axes[1], m.HB, 'heartbeat'), (axes[2], m.GPIO, 'data-ready')):
        ax.step(t, [1 if s.flags & bit else 0 for s in ss], where='post', color=INK, lw=1.2)
        ax.set_yticks([])
        ax.set_ylabel(name, rotation=0, ha='right', va='center')
    ev = [(s.tick, f) for s in ss for f in m.FLAG_NAMES[:6] if s.flags & (1 << m.FLAG_NAMES.index(f))]
    names = m.FLAG_NAMES[:6]
    for tick, f in ev:
        axes[3].plot(tick, names.index(f), 'o', color='#f47230', ms=5)
    axes[3].set_yticks(range(6))
    axes[3].set_yticklabels(names, fontsize=7)
    axes[3].set_xlabel('time (ms)')
    for ax in axes:
        ax.axvspan(win[0].tick, win[-1].tick, color='#257de0', alpha=0.08, lw=0)
        ax.axvline(run['event_triggered']['trigger_tick'], color='#257de0', lw=1)
    axes[0].text(win[-1].tick - 1, m.V_LOW + 0.04, 'window kept by the ring buffer (64 samples)',
                 color='#257de0', fontsize=8, ha='right')
    axes[0].set_title(f'Example run ({cls.replace("_", " ")}, seed {seed}): trigger line and kept window',
                      loc='left', color=INK)
    fig.savefig(out / 'example_trace.png')
    plt.close(fig)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    src = Path(argv[0]) if argv else Path('results/v2/results.json')
    res = json.loads(src.read_text())
    out = src.parent / 'figures'
    out.mkdir(exist_ok=True)
    fig_main(res, out)
    fig_per_class(res, out)
    fig_sweeps(res, out)
    fig_pre(res, out)
    fig_link(res, out)
    fig_example(out)
    print('figures written to', out)


if __name__ == '__main__':
    main()
