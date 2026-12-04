"""Run paired synthetic experiments and write machine-readable results."""
import argparse
import csv
import json
from pathlib import Path
from collections import Counter
from .core import CAUSES, scenario, periodic, triggered, diagnose, BUDGET, RESET, Sample


def evaluate(n=200, budget=BUDGET, seed_start=1000, miss_every=0):
    if n < 1 or budget < 2 or budget > 512:
        raise ValueError('invalid benchmark parameters')
    records = []
    pre = min(24, budget-1)
    for cause in CAUSES:
        for seed in range(seed_start, seed_start+n):
            trace, event = scenario(cause, seed)
            # Model a reset marker lost before the recorder can observe it.
            if event is not None and miss_every and seed % miss_every == 0:
                row = trace[event]
                trace[event] = Sample(row.tick, row.adc, row.heartbeat, row.status & ~RESET)
            # An event-only logger is a stronger baseline than periodic polling.
            event_rows = [r for r in trace if r.status & RESET][:budget]
            for method, rows in [('periodic', periodic(trace,budget)), ('event_only', event_rows), ('triggered', triggered(trace,budget,pre)), ('full_trace', trace)]:
                guess, _ = diagnose(rows)
                truth = 'healthy_or_unobserved' if cause == 'healthy' else cause
                detected = guess != 'healthy_or_unobserved'
                records.append(dict(method=method, cause=cause, seed=seed, event_tick=event, prediction=guess,
                                    detected=int(detected), correct=int(guess==truth), samples=len(rows)))
    summary = []
    for method in ('periodic','event_only','triggered','full_trace'):
        rr = [r for r in records if r['method']==method]
        faults = [r for r in rr if r['cause']!='healthy']
        healthy = [r for r in rr if r['cause']=='healthy']
        known = [r for r in rr if r['cause'] not in ('healthy','unknown_reset')]
        summary.append(dict(method=method, trials=len(rr), fault_recall=sum(r['detected'] for r in faults)/len(faults),
                            healthy_false_alarm=sum(r['detected'] for r in healthy)/len(healthy),
                            known_cause_accuracy=sum(r['correct'] for r in known)/len(known),
                            exact_label_accuracy=sum(r['correct'] for r in rr)/len(rr),
                            mean_samples=sum(r['samples'] for r in rr)/len(rr), max_samples=max(r['samples'] for r in rr)))
    return records,summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--trials-per-class',type=int,default=200)
    p.add_argument('--budget',type=int,default=BUDGET)
    p.add_argument('--seed',type=int,default=1000)
    p.add_argument('--miss-every',type=int,default=0,help='drop reset marker for every Nth seed; 0 disables')
    p.add_argument('--out',type=Path,default=Path('results'))
    args=p.parse_args()
    records,summary=evaluate(args.trials_per_class,args.budget,args.seed,args.miss_every)
    args.out.mkdir(parents=True,exist_ok=True)
    with (args.out/'trials.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0].keys());w.writeheader();w.writerows(records)
    (args.out/'summary.json').write_text(json.dumps(dict(trials_per_class=args.trials_per_class,seed=args.seed,budget=args.budget,miss_every=args.miss_every,methods=summary),indent=2)+'\n')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':
    main()
