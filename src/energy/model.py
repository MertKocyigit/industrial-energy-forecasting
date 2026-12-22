"""Expanding-origin validation. Every fit uses only complete, observable days."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from . import __version__
from .data import DAY, calendar_day, design


def folds(cfg):
    starts = [calendar_day(d, cfg) for d in cfg["validation_months"]]
    test = calendar_day(cfg["test_start"], cfg)
    if (
        test > calendar_day(cfg["test_end"], cfg)
        or not starts
        or sorted(set(starts + [test])) != starts + [test]
    ):
        raise ValueError("Validation windows must be ordered and precede the test")
    for start, stop in zip(starts, starts[1:] + [test]):
        # The very last validation day must be complete before model selection.
        last = stop - (2 if stop == test else 1) * DAY
        if start > last:
            raise ValueError("Empty validation window")
        yield start - 2 * DAY, start, last


def candidates(cfg):
    return {
        "weekly": None,
        **{
            f"ridge-{a:g}": make_pipeline(StandardScaler(), Ridge(alpha=a))
            for a in cfg["ridge_alpha"]
        },
        **{
            f"boost-{i}": HistGradientBoostingRegressor(
                **params, random_state=cfg["seed"], early_stopping=False
            )
            for i, params in enumerate(cfg["boosting"], 1)
        },
    }


def labels(usage, index):
    y = usage.reindex(index).to_numpy()
    if not np.isfinite(y).all() or (y < 0).any():
        raise ValueError("Missing or invalid targets")
    return y


def predict(model, x):
    raw = x.lag_672.to_numpy() if model is None else model.predict(x)
    if not np.isfinite(raw).all():
        raise ValueError("Nonfinite model output")
    return np.maximum(raw, 0).round(6), int((raw < 0).sum())


def training_data(usage, last, cfg):
    first = usage.index[0].normalize() + 7 * DAY
    if last < first:
        raise ValueError("Not enough training history")
    x, _ = design(usage, first, last, cfg)
    return x, labels(usage, x.index)


@threadpool_limits.wrap(limits=1)
def backtest(usage, cfg):
    results = []
    for end, start, last in folds(cfg):
        train, labels_train = training_data(usage, end, cfg)
        val, _ = design(usage, start, last, cfg)
        y = labels(usage, val.index)
        for name, model in candidates(cfg).items():
            if model is not None:
                model.fit(train, labels_train)
            pred, clipped = predict(model, val)
            errors = np.abs(pred - y)
            results.append(
                {
                    "method": name,
                    "train_end": str(end.date()),
                    "start": str(start.date()),
                    "end": str(last.date()),
                    "intervals": len(y),
                    "mae_kwh": errors.mean(),
                    "absolute_error": errors.sum(),
                    "clipped": clipped,
                }
            )
    periods = pd.DataFrame(results)
    ranking = periods.groupby("method", sort=False)[
        ["absolute_error", "intervals", "clipped"]
    ].sum()
    ranking["mae_kwh"] = ranking.absolute_error / ranking.intervals
    ranking = ranking.sort_values("mae_kwh", kind="stable").reset_index()
    return periods, ranking


@dataclass
class Frozen:
    method: str
    estimator: object
    version: str
    features: list[str]
    threshold: float
    config: str
    first_day: pd.Timestamp


@threadpool_limits.wrap(limits=1)
def fit(usage, cfg, method):
    start = calendar_day(cfg["test_start"], cfg)
    end = start - 2 * DAY
    train, y = training_data(usage, end, cfg)
    model = candidates(cfg)[method]
    if model is not None:
        model.fit(train, y)
    history = usage[usage.index < end + DAY]
    threshold = round(float(history.quantile(cfg["alert_quantile"])), 6)
    return Frozen(
        method,
        model,
        f"{method}-v{__version__}-{cfg['version']}",
        list(train.columns),
        threshold,
        cfg["version"],
        start,
    )


@threadpool_limits.wrap(limits=1)
def forecast(usage, cfg, frozen, first, last):
    if frozen.config != cfg["version"] or first < frozen.first_day:
        raise ValueError("Incompatible model configuration or forecast origin")
    x, stamp = design(usage, first, last, cfg)
    if list(x.columns) != frozen.features:
        raise ValueError("Feature schema differs from fitted model")
    y, clipped = predict(frozen.estimator, x)
    return stamp.assign(
        forecast_kwh=y, baseline_kwh=x.lag_672.to_numpy(), model_version=frozen.version
    ), clipped
