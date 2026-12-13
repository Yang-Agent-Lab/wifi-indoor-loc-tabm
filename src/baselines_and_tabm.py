#!/usr/bin/env python3
"""
Clean PyTorch + Tabular benchmark skeleton for multi-building WiFi indoor localization
(UJIIndoorLoc / IPIN public datasets): WKNN, Random Forest, XGBoost, and PLE-TabM interface.
"""
from dataclasses import dataclass
import numpy as np


@dataclass
class LocalizationMetrics:
    mean_error_m: float
    p95_error_m: float
    floor_accuracy: float


def compute_localization_metrics(
    pred_xy: np.ndarray,
    true_xy: np.ndarray,
    pred_floor: np.ndarray | None = None,
    true_floor: np.ndarray | None = None,
) -> LocalizationMetrics:
    """Compute unified Euclidean mean error, P95 tail error, and optional floor accuracy."""
    dist = np.linalg.norm(np.asarray(pred_xy, dtype=float) - np.asarray(true_xy, dtype=float), axis=1)
    floor_acc = 1.0
    if pred_floor is not None and true_floor is not None:
        floor_acc = float(np.mean(np.asarray(pred_floor) == np.asarray(true_floor)))
    return LocalizationMetrics(
        mean_error_m=float(np.mean(dist)),
        p95_error_m=float(np.percentile(dist, 95)),
        floor_accuracy=floor_acc,
    )


def preprocess_rssi(rssi: np.ndarray, missing_sentinel: float = 100.0, floor_dbm: float = -105.0) -> np.ndarray:
    """Normalize raw WiFi RSSI matrix into [0, 1] with consistent missing-AP encoding."""
    arr = np.asarray(rssi, dtype=np.float32).copy()
    missing = (arr >= missing_sentinel) | np.isnan(arr)
    arr[missing] = floor_dbm
    arr = np.clip(arr, floor_dbm, 0.0)
    return (arr - floor_dbm) / (0.0 - floor_dbm)


def wknn_predict(
    train_x: np.ndarray,
    train_y: np.ndarray,
    query_x: np.ndarray,
    k: int = 5,
    eps: float = 1e-6,
) -> np.ndarray:
    """Distance-weighted k-nearest neighbors coordinate baseline."""
    preds = np.zeros((len(query_x), train_y.shape[1]), dtype=np.float64)
    for i, q in enumerate(query_x):
        d = np.linalg.norm(train_x - q, axis=1)
        idx = np.argpartition(d, k)[:k]
        w = 1.0 / (d[idx] + eps)
        preds[i] = np.average(train_y[idx], axis=0, weights=w)
    return preds
