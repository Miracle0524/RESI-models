# How to Train a Model to Beat the Top

This guide covers the practical steps to train (or fine-tune) a model that can beat the current leader on the RESI subnet and take the 99% winner share.

---

## 1. Know the bar you need to clear

- **Validator metric:** Score = 1 − MAPE (same as local `miner-cli evaluate`).
- **To take the 99%:** Your **score** must be **more than 0.01** above the current best (e.g. if best is 82.54%, you need **> 83.54%**).
- **In MAPE terms:** Your MAPE must be **at least ~1 percentage point lower** than the leader’s (e.g. 17.5% → you need &lt; 16.5%).

So train with the goal of **reducing MAPE** (or a MAPE-like loss) on unseen data, not just MSE.

---

## 2. Data

### Schema (required)

- Use the **exact 79 features** and **order** from `real_estate/data/mappings/feature_config.yaml`.
- Target: **price** (or `actual_price`) in USD.
- The repo’s `train_ridge_model.py` expects a CSV with columns = feature names + target; missing features are filled with 0.

### Non-disclosure states (exclude from training)

Do **not** include these states in your training data (validator does not use them for scoring):

Alaska, Idaho, Kansas, Louisiana, Mississippi, Missouri, Montana, New Mexico, North Dakota, Texas, Utah, Wyoming.

### Quality and recency

- More **recent** sales are closer to what the validator sees (last 24h of sales).
- **Clean** prices and features (no zeros where they shouldn’t be, consistent units).
- **Large enough** dataset so a holdout set is meaningful (e.g. 10–20% holdout for local scoring).

---

## 3. Training strategy

### Option A: Use the top model as a base (recommended)

- The current top model (e.g. Zestimate 19/200) is public; you can use it as a **starting point**.
- **Fine-tune** on your own data (same 79 features, same ONNX input/output contract):
  - If the base is a neural net: unfreeze some layers and train with a small learning rate, or add layers and train.
  - If the base is tree/linear: you can train a new model that uses the same features and try to improve (e.g. more data, different architecture, or ensemble with the base).
- **Loss:** Prefer a loss that reflects MAPE or relative error (e.g. mean of `|y_true - y_pred| / y_true`) so optimization aligns with the subnet metric. MSE alone can underweight high-price errors.

### Option B: Train from scratch

- Use the same **feature order** as in `feature_config.yaml` (see `scripts/train_ridge_model.py` for a Ridge example).
- Optimize for **MAPE or a MAPE-like loss** during training.
- Keep model **&lt; 200 MB** and export to ONNX with input shape `(batch, 79)` and output `(batch,)` or `(batch, 1)`.

### Holdout and local scoring

- **Split your data:** e.g. 80% train, 20% holdout (or time-based if you have dates).
- Export the **holdout set** in the same format as `test_samples.json`: list of objects with `actual_price` and `features` (dict of feature name → value).
- After each training run:
  ```bash
  miner-cli evaluate --model.path ./model.onnx --data.path ./my_holdout.json
  ```
- Use this **local score as a proxy**: if it goes up (e.g. 0.84 → 0.86), you’re likely improving. It won’t equal the validator score but helps you iterate quickly.

---

## 4. Export and validate before submit

- **ONNX:** Input `(batch, 79)` float32, output `(batch,)` or `(batch, 1)` float32.
- **Size:** ≤ 200 MB.
- **Sanity check:**
  ```bash
  miner-cli evaluate --model.path ./model.onnx [--data.path ./my_holdout.json]
  ```
- Fix any interface/size/NaN issues; then submit when your local proxy suggests you’re above the current best + 0.01.

---

## 5. End-to-end workflow

| Step | Action |
|------|--------|
| 1 | Get data with 79 features + price; exclude non-disclosure states. |
| 2 | Train/validation split (or time-based); export holdout as JSON. |
| 3 | Train (from scratch or fine-tune top model); use MAPE-like loss if possible. |
| 4 | Export to ONNX; run `miner-cli evaluate --model.path ./model.onnx --data.path ./holdout.json`. |
| 5 | If local score &gt; current_best + 0.01 (e.g. &gt; 83.54% when best is 82.54%), submit. |
| 6 | Submit with `miner-cli submit`; wait for daily validator run. |

---

## 6. Repo resources

- **Feature order / schema:** `real_estate/data/mappings/feature_config.yaml`
- **Example training script:** `scripts/train_ridge_model.py` (Ridge + ONNX export; install deps with `uv sync --group train`)
- **Local scoring:** `miner-cli evaluate --model.path PATH [--data.path PATH]`
- **Submission:** `docs/MINER.md` (submit, HuggingFace, extrinsic_record.json)

Training to **beat the top** means: same features, MAPE-oriented training, strong holdout-based local scoring, and only submitting when your local proxy suggests you’re more than 0.01 above the current leader’s score.
