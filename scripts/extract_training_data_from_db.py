#!/usr/bin/env python3
"""
Extract training data from SqliteMinerStorage.sqlite and save as CSV for RESI training.

Reads DataEntity table (JSON BLOB per row), maps property + market_context to the
79-feature schema from real_estate/data/mappings/feature_config.yaml, and uses
market_context.final_sale_price as the target. Rows without a valid sale price are skipped.

Usage:
  uv run python scripts/extract_training_data_from_db.py \\
    --db /home/oldminer/46/resi/SqliteMinerStorage.sqlite \\
    --output training_data.csv
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
FEATURE_CONFIG_PATH = REPO_ROOT / "real_estate" / "data" / "mappings" / "feature_config.yaml"

# Property type to RESI one-hot key (must match feature_config boolean_fields)
PROPERTY_TYPE_MAP = {
    "SINGLE_FAMILY": "home_type_SINGLE_FAMILY",
    "MULTI_FAMILY": "home_type_MULTI_FAMILY",
    "MANUFACTURED": "home_type_MANUFACTURED",
    "LOT": "home_type_LOT",
    "CONDO": "home_type_HOME_TYPE_UNKNOWN",
    "TOWNHOUSE": "home_type_HOME_TYPE_UNKNOWN",
    "MOBILE": "home_type_MANUFACTURED",
}


def load_feature_order() -> list[str]:
    with open(FEATURE_CONFIG_PATH) as f:
        config = yaml.safe_load(f)
    return config.get("feature_order", [])


def safe_float(v, default=0.0):
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def safe_int(v, default=0):
    if v is None:
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def extract_row(blob: bytes, feature_order: list[str]) -> tuple[list[float], float] | None:
    """Parse one DataEntity content blob; return (feature_list, price) or None if no price."""
    try:
        d = json.loads(blob.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(d, dict):
        return None

    mc = d.get("market_context") or {}
    price = mc.get("final_sale_price")
    if price is None or not (isinstance(price, (int, float)) and price > 0):
        return None

    prop = d.get("property") or {}
    loc = prop.get("location") or {}
    size = prop.get("size") or {}
    feat = prop.get("features") or {}
    char = prop.get("characteristics") or {}
    school = prop.get("school") or {}
    utilities = prop.get("utilities") or {}

    # Numeric
    living_sqft = safe_float(size.get("house_size_sqft"))
    lot_acres = size.get("lot_size_acres")
    lot_sqft = safe_float(size.get("lot_size_sqft"))
    if lot_sqft == 0 and lot_acres is not None:
        lot_sqft = safe_float(lot_acres) * 43560.0

    bedrooms = safe_float(feat.get("bedrooms"))
    bathrooms = safe_float(feat.get("bathrooms"))
    lat = safe_float(loc.get("latitude"))
    lon = safe_float(loc.get("longitude"))
    year_built = safe_int(char.get("year_built"), default=0)
    from datetime import datetime, timezone
    current_year = datetime.now(timezone.utc).year
    property_age = (current_year - year_built) if year_built and year_built > 0 else 0.0
    stories = safe_float(feat.get("stories"))

    full_bath = safe_float(feat.get("full_bathrooms"))
    half_bath = safe_float(feat.get("half_bathrooms"))
    three_quarter = 0.0  # not in DB
    garage = safe_float(feat.get("garage_spaces"))
    total_parking = safe_float(feat.get("total_parking_spaces"))
    covered_parking = garage
    open_parking = max(0.0, total_parking - garage) if total_parking else 0.0

    hvac = feat.get("hvac_type") or {}
    cooling_list = hvac.get("cooling") or []
    heating_list = hvac.get("heating") or []
    cooling_count = len(cooling_list) if isinstance(cooling_list, list) else 0
    heating_count = len(heating_list) if isinstance(heating_list, list) else 0

    interior = feat.get("interior_features") or []
    exterior = feat.get("exterior_features") or []
    flooring = feat.get("flooring_type") or []
    sewer_list = utilities.get("sewer_type") or []
    water_list = utilities.get("water_source") or []

    def school_rating(s):
        if not s or not isinstance(s, dict):
            return 0.0
        return safe_float(s.get("rating"))

    def school_dist(s):
        if not s or not isinstance(s, dict):
            return 0.0
        return safe_float(s.get("distance"))

    es = school.get("elementary_school")
    ms = school.get("middle_school")
    hs = school.get("high_school")
    er = school_rating(es)
    mr = school_rating(ms)
    hr = school_rating(hs)
    avg_rating = (er + mr + hr) / 3.0 if (er or mr or hr) else 0.0
    max_rating = max(er, mr, hr)
    min_dist = 999.0
    for s in (es, ms, hs):
        dist = school_dist(s)
        if dist and dist > 0:
            min_dist = min(min_dist, dist)
    if min_dist == 999.0:
        min_dist = 0.0
    school_count = sum(1 for x in (es, ms, hs) if x and isinstance(x, dict))

    total_bathrooms = full_bath + half_bath * 0.5 + three_quarter * 0.75
    if total_bathrooms == 0 and bathrooms > 0:
        total_bathrooms = bathrooms

    lot_to_living = (lot_sqft / living_sqft) if living_sqft and lot_sqft else 0.0
    beds_per_bath = (bedrooms / bathrooms) if bathrooms else 0.0

    amenity_count = (
        len(interior) + len(exterior) + len(flooring)
        + cooling_count + heating_count
        + (1 if feat.get("pool") else 0) + (1 if feat.get("fireplace") else 0)
    )

    # Sale history (simplified; DB may not have prior sale)
    previous_sale_price = 0.0
    years_since_last_sale = 0.0
    months_since_last_sale = 0.0
    price_change_since_last_sale = 0.0
    price_appreciation_rate = 0.0
    annual_appreciation_rate = 0.0
    home_sales = d.get("home_sales") if isinstance(d.get("home_sales"), dict) else {}
    sales_history = home_sales.get("sales_history") or []
    if not isinstance(sales_history, list):
        sales_history = []
    if sales_history and len(sales_history) >= 2:
        # Use last sale as "previous" if we have multiple
        prev = sales_history[-2]
        if isinstance(prev, dict) and "value" in prev:
            previous_sale_price = safe_float(prev.get("value"))

    # Booleans
    pool_val = feat.get("pool")
    has_pool = 1.0 if pool_val else 0.0
    has_fireplace = 1.0 if feat.get("fireplace") else 0.0
    has_garage = 1.0 if garage and garage > 0 else 0.0
    has_attached_garage = 0.0  # not in DB
    has_cooling = 1.0 if cooling_count > 0 else 0.0
    has_heating = 1.0 if heating_count > 0 else 0.0
    has_view = 0.0
    has_spa = 1.0 if (pool_val and "spa" in str(pool_val).lower()) else 0.0
    has_any_pool_or_spa = 1.0 if (has_pool or has_spa) else 0.0
    has_basement = 0.0
    has_open_parking = 1.0 if open_parking > 0 else 0.0
    has_home_warranty = 0.0
    is_new_construction = 1.0 if property_age is not None and property_age <= 2 else 0.0
    is_senior_community = 0.0
    has_waterfront_view = 0.0
    has_central_air = 1.0 if cooling_count > 0 else 0.0
    has_forced_air_heating = 0.0
    has_natural_gas = 0.0
    has_hardwood_floors = 0.0
    has_tile_floors = 0.0
    has_previous_sale_data = 1.0 if previous_sale_price and previous_sale_price > 0 else 0.0
    is_recent_flip = 0.0

    # Property type one-hot (exactly one should be 1.0)
    pt = (char.get("property_type") or "").strip().upper() or None
    known_types = ("SINGLE_FAMILY", "MULTI_FAMILY", "MANUFACTURED", "LOT", "CONDO", "TOWNHOUSE", "MOBILE")
    home_type_SINGLE_FAMILY = 1.0 if pt == "SINGLE_FAMILY" else 0.0
    home_type_MULTI_FAMILY = 1.0 if pt == "MULTI_FAMILY" else 0.0
    home_type_MANUFACTURED = 1.0 if pt in ("MANUFACTURED", "MOBILE") else 0.0
    home_type_LOT = 1.0 if pt == "LOT" else 0.0
    home_type_HOME_TYPE_UNKNOWN = 1.0 if pt in ("CONDO", "TOWNHOUSE") else 0.0
    home_type_nan = 1.0 if (not pt or pt not in known_types) else 0.0

    # Build ordered feature vector
    numeric_and_derived = {
        "living_area_sqft": living_sqft,
        "lot_size_sqft": lot_sqft,
        "bedrooms": bedrooms,
        "bathrooms": bathrooms,
        "latitude": lat,
        "longitude": lon,
        "year_built": float(year_built) if year_built else 0.0,
        "property_age": float(property_age),
        "stories": stories,
        "bathrooms_full": full_bath,
        "bathrooms_half": half_bath,
        "bathrooms_three_quarter": three_quarter,
        "garage_capacity": garage,
        "covered_parking_capacity": covered_parking,
        "open_parking_capacity": open_parking,
        "parking_capacity_total": total_parking,
        "fireplaces_count": 1.0 if has_fireplace else 0.0,
        "cooling_count": float(cooling_count),
        "heating_count": float(heating_count),
        "appliances_count": 0.0,
        "flooring_count": float(len(flooring)),
        "construction_materials_count": 0.0,
        "interior_features_count": float(len(interior)),
        "exterior_features_count": float(len(exterior)),
        "community_features_count": 0.0,
        "parking_features_count": 0.0,
        "pool_features_count": 1.0 if has_pool else 0.0,
        "laundry_features_count": 0.0,
        "lot_features_count": 0.0,
        "view_features_count": 0.0,
        "sewer_count": float(len(sewer_list)),
        "water_source_count": float(len(water_list)),
        "electric_count": 0.0,
        "school_count": float(school_count),
        "min_school_distance": min_dist,
        "avg_school_rating": avg_rating,
        "max_school_rating": max_rating,
        "elementary_rating": er,
        "middle_rating": mr,
        "high_rating": hr,
        "total_parking": total_parking,
        "total_bathrooms": total_bathrooms,
        "lot_to_living_ratio": lot_to_living,
        "beds_per_bath": beds_per_bath,
        "total_amenity_count": float(amenity_count),
        "previous_sale_price": previous_sale_price,
        "years_since_last_sale": years_since_last_sale,
        "months_since_last_sale": months_since_last_sale,
        "price_change_since_last_sale": price_change_since_last_sale,
        "price_appreciation_rate": price_appreciation_rate,
        "annual_appreciation_rate": annual_appreciation_rate,
    }
    booleans = {
        "has_basement": has_basement,
        "has_garage": has_garage,
        "has_attached_garage": has_attached_garage,
        "has_cooling": has_cooling,
        "has_heating": has_heating,
        "has_fireplace": has_fireplace,
        "has_spa": has_spa,
        "has_view": has_view,
        "has_pool": has_pool,
        "has_open_parking": has_open_parking,
        "has_home_warranty": has_home_warranty,
        "is_new_construction": is_new_construction,
        "is_senior_community": is_senior_community,
        "has_waterfront_view": has_waterfront_view,
        "has_central_air": has_central_air,
        "has_forced_air_heating": has_forced_air_heating,
        "has_natural_gas": has_natural_gas,
        "has_hardwood_floors": has_hardwood_floors,
        "has_tile_floors": has_tile_floors,
        "has_any_pool_or_spa": has_any_pool_or_spa,
        "has_previous_sale_data": has_previous_sale_data,
        "is_recent_flip": is_recent_flip,
        "home_type_SINGLE_FAMILY": home_type_SINGLE_FAMILY,
        "home_type_MULTI_FAMILY": home_type_MULTI_FAMILY,
        "home_type_MANUFACTURED": home_type_MANUFACTURED,
        "home_type_LOT": home_type_LOT,
        "home_type_HOME_TYPE_UNKNOWN": home_type_HOME_TYPE_UNKNOWN,
        "home_type_nan": home_type_nan,
    }
    all_features = {**numeric_and_derived, **booleans}

    row = [all_features.get(name, 0.0) for name in feature_order]
    return (row, float(price))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract RESI training CSV from SqliteMinerStorage.sqlite (DataEntity table).",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("/home/oldminer/46/resi/SqliteMinerStorage.sqlite"),
        help="Path to SqliteMinerStorage.sqlite",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("training_data.csv"),
        help="Output CSV path.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Max rows to export (0 = all).",
    )
    args = parser.parse_args()

    if not args.db.exists():
        print(f"Error: database not found: {args.db}")
        return 1

    feature_order = load_feature_order()
    print(f"Feature order: {len(feature_order)} columns")

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    cur = conn.execute("SELECT content FROM DataEntity")
    rows_written = 0
    skipped = 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w") as f:
        f.write(",".join(feature_order + ["price"]) + "\n")
        while True:
            batch = cur.fetchmany(5000)
            if not batch:
                break
            for (blob,) in batch:
                result = extract_row(blob, feature_order)
                if result is None:
                    skipped += 1
                    continue
                feat_row, price = result
                line = ",".join(str(x) for x in feat_row) + "," + str(price) + "\n"
                f.write(line)
                rows_written += 1
                if args.limit and rows_written >= args.limit:
                    break
            if args.limit and rows_written >= args.limit:
                break

    conn.close()
    print(f"Wrote {rows_written} rows to {args.output} (skipped {skipped} rows without sale price).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
