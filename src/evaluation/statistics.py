import numpy as np


def block_bootstrap_mean(frame, value_col, block_col, replicates=2000, seed=2026):
    """Mean CI by resampling temporal blocks, never individual correlated rows."""
    clean = frame[[block_col, value_col]].dropna()
    block_means = clean.groupby(block_col, sort=False)[value_col].mean().to_numpy(dtype=float)
    if not len(block_means):
        return {"mean": None, "ci_low": None, "ci_high": None, "block_n": 0, "replicates": replicates}
    rng = np.random.default_rng(seed)
    sampled = rng.choice(block_means, size=(replicates, len(block_means)), replace=True).mean(axis=1)
    low, high = np.quantile(sampled, [.025, .975])
    return {"mean": float(block_means.mean()), "ci_low": float(low), "ci_high": float(high),
            "block_n": int(len(block_means)), "replicates": int(replicates)}
