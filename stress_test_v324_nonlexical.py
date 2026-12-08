#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, importlib.util, json, random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "audit_v324_nonlexical_structure.py"
spec = importlib.util.spec_from_file_location("audit", SRC)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
A_NAME = a.A_NAME
B_NAME = a.B_NAME
EXPECTED = {
    A_NAME: "8e6f1b1e677bb611d1f9fe86c701af81833eb8f08fea7c75eccfd39129e5ed8c",
    B_NAME: "9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae",
}


def acc(xs, ys, indices, scale=None):
    def pick(v):
        return tuple(v[i] / scale[i] if scale else v[i] for i in indices)

    return a.loo_accuracy([pick(v) for v in xs], [pick(v) for v in ys])


def paired_swap_acc(xs, ys, indices, seed):
    """Randomize direction within aligned source pairs, preserving pair dependence."""
    rng = random.Random(seed)
    swapped = [rng.getrandbits(1) for _ in xs]
    perm_xs = [y if swap else x for x, y, swap in zip(xs, ys, swapped)]
    perm_ys = [x if swap else y for x, y, swap in zip(xs, ys, swapped)]
    return acc(perm_xs, perm_ys, indices)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "v324_nonlexical_robustness.json")
    args = parser.parse_args()
    A = args.data_dir / A_NAME
    B = args.data_dir / B_NAME
    actual = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (A, B)}
    if actual != EXPECTED:
        raise SystemExit(f"hash mismatch: {actual}")
    ta, tb = a.texts(A), a.texts(B)
    changed = [i for i, (x, y) in enumerate(zip(ta, tb)) if x != y]
    av = [a.vec(ta[i]) for i in changed]
    bv = [a.vec(tb[i]) for i in changed]
    idx = tuple(range(len(a.FEATURES)))
    pooled = av + bv
    scale = []
    for j in idx:
        vals = [v[j] for v in pooled]
        s = (sum((x - sum(vals) / len(vals)) ** 2 for x in vals) / len(vals)) ** 0.5
        scale.append(s or 1.0)
    loo = {a.FEATURES[j]: round(acc(av, bv, tuple(i for i in idx if i != j)), 4) for j in idx}
    null = [paired_swap_acc(av, bv, idx, seed) for seed in range(1000)]
    report = {
        "schema": "mac.v324-nonlexical-robustness.v2",
        "task": "task_c2202b56a89743a398c154249dc7b1d4",
        "source_sha256": actual,
        "changed_pairs": len(changed),
        "cohort_direction": {"accepted": A.name, "rejected": B.name},
        "raw_l1_accuracy": round(acc(av, bv, idx), 4),
        "zscale_l1_accuracy": round(acc(av, bv, idx, scale), 4),
        "leave_one_feature_out_accuracy": loo,
        "paired_label_swap_null": {
            "trials": len(null),
            "seed_range": "0..999",
            "mean_accuracy": round(sum(null) / len(null), 4),
            "max_accuracy": round(max(null), 4),
            "count_ge_observed": sum(x >= acc(av, bv, idx) for x in null),
            "empirical_p_add_one": round(
                (1 + sum(x >= acc(av, bv, idx) for x in null)) / (1 + len(null)), 6
            ),
        },
        "interpretation": "The structural separation is not an artifact of one feature or raw feature scale if both robustness checks remain high. Within-pair label swaps preserve source-pair dependence and test whether direction is exchangeable; they do not test human recognizability.",
        "training_launched": False,
        "inference_launched": False,
    }
    out = args.output
    out.write_text(json.dumps(report, indent=2) + chr(10))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
