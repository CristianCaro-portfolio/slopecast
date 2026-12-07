"""Small geometry helpers. No GIS stack needed for point-to-point distances."""

from __future__ import annotations

import numpy as np
import pandas as pd

EARTH_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_KM * np.arcsin(np.sqrt(a))


def pairs_within(
    left: pd.DataFrame,
    right: pd.DataFrame,
    radius_km: float,
    left_key: str,
    right_key: str,
    left_xy=("lat", "lon"),
    right_xy=("lat", "lon"),
) -> pd.DataFrame:
    """All (left, right) pairs closer than radius_km, with the distance."""
    la = left[left_xy[0]].to_numpy()[:, None]
    lo = left[left_xy[1]].to_numpy()[:, None]
    ra = right[right_xy[0]].to_numpy()[None, :]
    ro = right[right_xy[1]].to_numpy()[None, :]
    d = haversine_km(la, lo, ra, ro)
    i, j = np.nonzero(d <= radius_km)
    return pd.DataFrame(
        {
            left_key: left[left_key].to_numpy()[i],
            right_key: right[right_key].to_numpy()[j],
            "dist_km": d[i, j],
        }
    )
