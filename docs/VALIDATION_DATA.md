# Where Validators Get Validation Data and What It Is

This doc answers: **where** validators get the data they use to score models, and **what kind of data** it is.

---

## 1. Where validators get the data

Validators **do not** generate or store the validation set themselves. They fetch it from a **central API** that only authorized validators can use.

| What | Value (defaults from code) |
|------|----------------------------|
| **API base URL** | `https://dashboard.resilabs.ai` (config: `VALIDATION_DATA_URL`) |
| **Endpoint** | `POST /api/auth/validation-set` |
| **Authentication** | **Hotkey-signed request**: validator signs the request with their Bittensor hotkey; the API checks that the hotkey belongs to a registered validator and then returns time-limited access to the data. |
| **What the API returns** | Metadata plus **presigned S3 URLs** (e.g. for a validation set file and optional raw state files). Validators then **download the actual data** from those URLs (e.g. S3). |

So the flow is:

1. Validator calls **dashboard.resilabs.ai** → `POST /api/auth/validation-set` (with signed headers).
2. API validates the hotkey and returns **presigned URLs** (e.g. for a `validation_set` file and `rawDataFiles`).
3. Validator **downloads the validation set** from the presigned URL (typically an S3-backed file).
4. That downloaded content is parsed as JSON and used as the **validation dataset** for that day’s run.

Miners **cannot** call this API successfully: they don’t have a validator hotkey, so they can’t get the presigned URLs or the validation set. The data is **validator-only**.

---

## 2. What kind of data it is

Conceptually (as in the README): **recent US residential real estate sales** — e.g. “last 24 hours” of sales used for that day’s evaluation. The exact definition of “last 24 hours” and which states/sources are included is determined by the **dashboard/backend** that builds the validation set, not by the validator code.

In the **validator code**, the data is used as follows:

- **Structure:** A list of **property records**. Each record is a JSON object (dict).
- **Required field for scoring:** Each record must have a **`price`** field (the actual sale price in USD). This is the **ground truth** used to compute MAPE and score.
- **Required fields for inference:** Each record must contain all inputs required by the **feature encoder**, which uses `real_estate/data/mappings/feature_config.yaml`. That means the same **79 features** miners use (e.g. `living_area_sqft`, `lot_size_sqft`, `bedrooms`, `bathrooms`, `latitude`, `longitude`, and all other numeric, boolean, and transformed fields in that config). So each property is a “full” record with sale price and feature inputs.

So in practice the validation set is:

- **One record per property** in the daily validation set.
- **Each record:** `price` (ground truth) + all fields needed to build the **79-dimensional feature vector** (same schema as in `feature_config.yaml`).
- **States:** The Miner guide says validation does **not** use non-disclosure states (AK, ID, KS, LA, MS, MO, MT, NM, ND, TX, UT, WY). So the validation set is built from **disclosure states** only (the dashboard/backend is responsible for that).

The validator then:

1. Builds **ground_truth** = list of `price` from each property.
2. Encodes each property with **FeatureEncoder** → **(N, 79)** feature matrix.
3. Runs each miner’s ONNX model on that matrix → predictions.
4. Computes **MAPE** between predictions and **ground_truth**, then **score = 1 − MAPE**.

---

## 3. Accepted JSON formats for the validation set file

The file downloaded from the presigned URL can be:

- A **list** of property objects: `[{ "price": ..., ... }, ...]`
- An object with a **`properties`** key: `{ "properties": [{ "price": ..., ... }, ...] }`
- An object with a **`records`** key: `{ "records": [{ "price": ..., ... }, ...] }` (dashboard v1.0 format)

Each element must have **`price`** and all fields required by the feature config so that encoding and scoring succeed.

---

## 4. Summary

| Question | Answer |
|----------|--------|
| **Where do validators get the data?** | From the **RESI dashboard API** (`https://dashboard.resilabs.ai`), which returns **presigned URLs**; validators download the actual validation set from those URLs (e.g. S3). |
| **Who can get it?** | Only **validators** (hotkey-signed request; miners don’t have validator keys). |
| **What is the data?** | **Real estate property records** with **sale price** (`price`) and **all 79 feature fields** (same schema as `feature_config.yaml`), for **disclosure states**, typically representing **recent sales** (e.g. last 24 hours) for that evaluation day. |
| **How is it used?** | Ground truth = `price`; features = encoded from each property; validators run miner models on the features and compute MAPE vs. `price`, then score = 1 − MAPE. |

The exact source of the underlying sales data (which feeds the dashboard/backend) is not in this repo; the validator only knows “fetch from dashboard API → download from presigned URL → parse JSON → encode and score.”
