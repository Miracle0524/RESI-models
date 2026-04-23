# Timing, Commit Cutoff, and Evaluation (Subnet 46)

This doc clarifies **when** things happen: submission, commit cutoff, reveal, validation data, and evaluation. All times below use **UTC** unless noted.

---

## 1. The big picture (one daily cycle)

```
  You submit on-chain          Commit cutoff (earliest block that counts)
  (commit + optional           for *today’s* evaluation is roughly here.
   commit-reveal)                    │
       │                             │
       ▼                             ▼
  ─────●─────────────────────────────●──────────────●──────────────►  time
       │                             │              │
       │   ~28–31 h (age required)   │   Evaluation │
       │                             │   (e.g. 18:00 UTC)
       │                             │   Validators fetch data,
       │                             │   run models, set weights
       └─────────────────────────────┴──────────────┘
                Your commitment must be this old
                to be included in this evaluation.
```

- **Evaluation** runs **once per day** at a fixed time (e.g. **18:00 UTC**).
- Only commitments **older than the commit cutoff** are eligible for that run.
- So you must submit **early enough** that your commitment is old enough by evaluation time.

---

## 2. Key times (defaults from code)

| What | Default | Meaning |
|------|--------|--------|
| **Evaluation time** | **18:00 UTC** (hour=18, minute=0) | When validators fetch validation data and run the daily evaluation. |
| **Commit cutoff (age)** | **8400 blocks** | Your commitment’s **block number** must be ≤ (current_block − 8400) to be eligible. |
| **Block time (Bittensor)** | ~12 s | So 8400 blocks ≈ **28 hours**. (README sometimes says “~31 hours”; production may use a different block count.) |
| **Commit–reveal** | **360 blocks** (~72 min) | If you use commit–reveal, your commitment is hidden until this many blocks after you submit. |

So in practice: **submit at least ~28–31 hours before 18:00 UTC** if you want to be in **that day’s** evaluation.

---

## 3. Commit cutoff (detailed)

- **Commit cutoff** = “your commitment must be this old to be evaluated today.”
- Implemented as: at evaluation time, validators use **current block** and only consider commitments whose **commit block** is ≤ `current_block − model_min_commitment_age_blocks`.
- Default **model_min_commitment_age_blocks = 8400** → about **28 hours** at 12 s/block.
- So:
  - **Commit cutoff time** ≈ evaluation time minus ~28 h (e.g. 18:00 UTC − 28 h ≈ **14:00 UTC previous day**).
  - If you commit **after** that cutoff (e.g. Monday 15:00 UTC), you are **too new** for Tuesday 18:00 UTC evaluation; you’ll be eligible for **Wednesday 18:00 UTC** (once 8400 more blocks have passed).

So “commit cutoff” is not a single wall-clock time; it’s “your commit block must be at least 8400 blocks before the block at which evaluation runs.”

---

## 4. Commit–reveal (optional, default on)

- When you run **miner-cli submit**, by default **commit–reveal** is enabled.
- Your commitment (hash + repo id) is **encrypted** and only **revealed** after **360 blocks** (~72 minutes).
- Until then, others cannot see what you committed (no front‑running).
- **Validators** can only use your model **after** it’s revealed; they also require it to be **old enough** (commit cutoff above). So:
  - You submit at block N → revealed at block N+360.
  - You are eligible for an evaluation at block M only if (M − your_commit_block) ≥ 8400. So you need N+8400 ≤ M; the 360-block reveal is always earlier than that.

So for **eligibility**, the binding constraint is the **commit cutoff (8400 blocks)**, not the 360-block reveal.

---

## 5. Validation data (what is “unseen” data?)

- Validators fetch the **daily validation set** at the scheduled time (e.g. 18:00 UTC).
- That set is built from **recent sales** (conceptually “last 24 hours” of data).
- Because of the **commit cutoff**, every model in that run was committed **before** that 24‑hour window (and long before the exact validation set exists). So models are scored on data they could not have seen at commit time.

---

## 6. Validator schedule (what validators do when)

Rough timeline for **evaluation at 18:00 UTC** (with default 3 h pre-download, 30 min catch-up):

| Time (UTC) | What |
|------------|------|
| **15:00** | Pre-download phase starts: validators start downloading miner models (spread over ~2.5 h). |
| **17:30** | Catch-up: retry any failed downloads. |
| **18:00** | Validation data is fetched; evaluation runs (inference on all eligible models, MAPE, winner selection, weights). |
| After 18:00 | Weights are set on chain (subject to epoch length; validators may set weights periodically). |

So **evaluation** and **scoring** happen at the scheduled time (e.g. 18:00 UTC); **commit cutoff** is what decides who is **in** that evaluation.

---

## 7. Miner timeline (what you care about)

| When | What you do / what matters |
|------|----------------------------|
| **Any time** | Train, run `miner-cli evaluate --model.path ... [--data.path ...]`. |
| **At least ~28–31 h before 18:00 UTC** | Submit: `miner-cli submit` (commit goes on chain; commit–reveal hides it for ~72 min). |
| **Before validators run** | Make sure your HuggingFace repo is **public**, has **model.onnx**, **LICENSE**, and **extrinsic_record.json**. |
| **~72 min after submit** | Commitment is revealed (if using commit–reveal). Validators still won’t use it until it’s **old enough** (8400 blocks). |
| **Next 18:00 UTC** (if you committed early enough) | Your model is eligible; validators include it in that day’s evaluation and you get a score. |

So:
- **Submission** = when your commitment is recorded on chain (and optionally hidden for 360 blocks).
- **Commit cutoff** = “commit block must be at least 8400 blocks before the evaluation block” (≈ 28 h before evaluation).
- **Evaluation** = once per day at the scheduled time (e.g. 18:00 UTC); only commitments that pass the cutoff are included.

---

## 8. Quick answers

| Question | Answer |
|----------|--------|
| When does evaluation run? | **Once per day**, at a fixed time (default **18:00 UTC**). |
| What is “commit cutoff”? | Your commitment must be **at least 8400 blocks old** (~28 h) at evaluation time to be included in that run. |
| When should I submit to be in tomorrow’s eval? | Submit **no later than ~28–31 hours before** the next 18:00 UTC (e.g. by ~14:00 UTC the previous day for the next day’s 18:00 UTC run). |
| What is commit–reveal? | Your commitment is hidden for **360 blocks** (~72 min) after submit so others can’t front-run; it doesn’t change the commit cutoff. |
| When do I see my score? | After the next evaluation that includes your model (after 18:00 UTC on a day when your commitment was old enough); then weights/emissions follow the normal chain schedule. |

If validators change **VALIDATION_DATA_SCHEDULE_HOUR** / **MODEL_MIN_COMMITMENT_AGE_BLOCKS**, the numbers above shift accordingly; the **logic** (commit age in blocks, one daily eval at a fixed time) stays the same.
