#!/usr/bin/env python3
"""
Causal online temporal filters (EMA and 2D constant-velocity Kalman filter)
for indoor localization trajectory smoothing without future lookahead.
"""
import numpy as np


def causal_ema(coords: np.ndarray, alpha: float = 0.45) -> np.ndarray:
    """Strictly causal exponential moving average over 2D trajectory predictions."""
    x = np.asarray(coords, dtype=np.float64)
    out = np.empty_like(x)
    out[0] = x[0]
    for t in range(1, len(x)):
        out[t] = alpha * x[t] + (1.0 - alpha) * out[t - 1]
    return out


def causal_kalman_2d(
    coords: np.ndarray,
    dt: float = 1.0,
    process_var: float = 0.5,
    meas_var: float = 4.0,
) -> np.ndarray:
    """Strictly causal 2D constant-velocity Kalman filter (state: [x, y, vx, vy])."""
    z = np.asarray(coords, dtype=np.float64)
    F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)
    H = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], dtype=np.float64)
    Q = process_var * np.eye(4, dtype=np.float64)
    R = meas_var * np.eye(2, dtype=np.float64)

    state = np.array([z[0, 0], z[0, 1], 0.0, 0.0], dtype=np.float64)
    P = np.eye(4, dtype=np.float64) * 10.0
    out = np.empty_like(z)
    out[0] = z[0]

    for t in range(1, len(z)):
        state = F @ state
        P = F @ P @ F.T + Q
        y = z[t] - H @ state
        S = H @ P @ H.T + R
        K = P @ H.T @ np.linalg.inv(S)
        state = state + K @ y
        P = (np.eye(4) - K @ H) @ P
        out[t] = state[:2]
    return out
