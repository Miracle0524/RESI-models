#!/usr/bin/env python3
"""
Train a Ridge regression model for RESI subnet 46 and export to ONNX.

Uses the feature order from real_estate/data/mappings/feature_config.yaml
so the model matches validator expectations (80 features in, 1 price out).

Expected training data: CSV with columns matching feature names from
feature_config.yaml, plus one target column (e.g. "price" or "actual_price").
Missing feature columns are filled with 0.

Usage:
  uv sync --group train
  uv run python scripts/train_ridge_model.py --data training_data.csv --target price --output model.onnx

Example CSV columns (subset): living_area_sqft, lot_size_sqft, bedrooms, bathrooms,
  latitude, longitude, ..., price
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

# Repo root (parent of scripts/)
REPO_ROOT = Path(__file__).resolve().parent.parent
FEATURE_CONFIG_PATH = REPO_ROOT / "real_estate" / "data" / "mappings" / "feature_config.yaml"


def load_feature_order() -> list[str]:
    """Load feature order from repo feature_config.yaml."""
    if not FEATURE_CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Feature config not found: {FEATURE_CONFIG_PATH}. "
            "Run this script from the repo root."
        )
    with open(FEATURE_CONFIG_PATH) as f:
        config = yaml.safe_load(f)
    order = config.get("feature_order", [])
    if not order:
        raise ValueError("feature_order is empty in feature_config.yaml")
    return order


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train Ridge model for RESI subnet 46 and export to ONNX.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--data",
        type=Path,
        required=True,
        help="Path to training CSV (columns = feature names + target column).",
    )
    parser.add_argument(
        "--target",
        type=str,
        default="price",
        help="Name of target column (price in USD). Default: price.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("model.onnx"),
        help="Output path for ONNX model. Default: model.onnx.",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=1.0,
        help="Ridge regularization strength. Default: 1.0.",
    )
    parser.add_argument(
        "--no-scaler",
        action="store_true",
        help="Do not use StandardScaler (use raw features).",
    )
    args = parser.parse_args()

    # Optional deps only when actually running training
    try:
        import numpy as np
        import pandas as pd
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
    except ImportError as e:
        print(
            "Training dependencies missing. Install with: uv sync --group train",
            file=sys.stderr,
        )
        raise SystemExit(1) from e

    feature_order = load_feature_order()
    n_features = len(feature_order)
    print(f"Feature order loaded: {n_features} features")

    if not args.data.exists():
        print(f"Error: data file not found: {args.data}", file=sys.stderr)
        return 1

    df = pd.read_csv(args.data)
    if args.target not in df.columns:
        print(
            f"Error: target column '{args.target}' not in CSV. Columns: {list(df.columns)}",
            file=sys.stderr,
        )
        return 1

    # Drop rows with missing target
    y_raw = pd.to_numeric(df[args.target], errors="coerce")
    valid = y_raw.notna()
    df = df.loc[valid].copy()
    y = np.asarray(y_raw.loc[valid], dtype=np.float64)

    # Build X in exact feature order; fill missing with 0
    X = np.zeros((len(df), n_features), dtype=np.float32)
    for i, name in enumerate(feature_order):
        if name in df.columns:
            X[:, i] = pd.to_numeric(df[name], errors="coerce").fillna(0).astype(np.float32)
        # else stays 0

    if len(X) == 0 or len(y) == 0:
        print("Error: no valid rows after loading (check for numeric target and features).", file=sys.stderr)
        return 1

    print(f"Training samples: {len(X)}")

    if args.no_scaler:
        model = Ridge(alpha=args.alpha)
    else:
        model = Pipeline(
            [
                ("scaler", StandardScaler()),
                ("ridge", Ridge(alpha=args.alpha)),
            ]
        )

    model.fit(X, y)

    # Export to ONNX: input (batch, 80) float32, output (batch,) or (batch, 1)
    initial_types = [("float_input", FloatTensorType([None, n_features]))]
    onnx_model = convert_sklearn(model, initial_types=initial_types, target_opset=17)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "wb") as f:
        f.write(onnx_model.SerializeToString())

    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(f"Saved ONNX model to {args.output} ({size_mb:.2f} MB)")
    if size_mb > 200:
        print("Warning: model exceeds 200 MB subnet limit.", file=sys.stderr)

    print("Next: miner-cli evaluate --model.path", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
