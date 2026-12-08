"""Route optical media by the linear support-vector margin of a drive probe.

The evaluation is deterministic and invariant to the order in which the batch
was transmitted:

* rows are canonicalized by their stable disc ``id`` before anything else;
* folds are assigned with a fixed seed on that canonical order, so a shuffled
  re-upload yields exactly the same fold for every disc;
* every disc is scored by an out-of-fold model that was fit without that disc
  (stratified K-fold cross-validation);
* the audit metric is the balanced accuracy over all out-of-fold predictions,
  i.e. every score used for the gate comes from a model that did not fit the
  scored disc;
* each published row carries the margin and the largest contributor of the
  fold model that excluded that disc, plus its fold number for provenance.
"""
import numpy as np
from sklearn.metrics import balanced_accuracy_score, confusion_matrix
from sklearn.model_selection import StratifiedKFold
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC

from src.domain.contract import canonical_rows
from src.domain.numeric import binary_labels, matrix, number


CHANNELS = ("c2_errors", "retry_rate", "seek_jitter_ms", "read_speed_x")
BULK_MARGIN = 0.45

# Fixed evaluation contract: never derive fold membership from upload order or
# from wall-clock randomness, otherwise a line-shuffled retransmission would
# move discs between fit and held-out sets and flip the verdict.
OOF_FOLDS = 5
FOLD_SEED = 26
MODEL_SEED = 13


def _fold_model(data, labels, train_idx, test_idx, penalty):
    """Fit one fold pipeline on train only and score the held-out fold."""
    scaler = StandardScaler().fit(data[train_idx])
    model = LinearSVC(
        C=penalty, class_weight="balanced", dual=False, random_state=MODEL_SEED,
    )
    model.fit(scaler.transform(data[train_idx]), labels[train_idx])
    scaled_test = scaler.transform(data[test_idx])
    signed = model.decision_function(scaled_test)
    return {
        "scaled": scaled_test,
        "scores": np.asarray(signed, dtype=float),
        "weights": model.coef_.ravel(),
        "intercept": float(model.intercept_[0]),
    }


def evaluate(rows, params):
    canonical = canonical_rows(rows)
    data = matrix(canonical, CHANNELS)
    labels = binary_labels(canonical, "accepted")
    if (np.std(data, axis=0) > 1e-9).sum() < 2:
        raise ValueError("The drive calibration requires variation in at least two probe measurements.")

    # binary_labels already requires at least five members of each label; the
    # fold count is capped by the smallest class so stratification always works.
    class_counts = np.bincount(labels, minlength=2)
    n_splits = max(2, min(OOF_FOLDS, int(class_counts.min())))
    splitter = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=FOLD_SEED)

    oof_scores = np.zeros(len(canonical), dtype=float)
    oof_predictions = np.zeros(len(canonical), dtype=int)
    fold_index = np.zeros(len(canonical), dtype=int)
    scaled_by_disc = {}
    weights_by_disc = {}
    fold_diagnostics = []
    weight_sum = np.zeros(len(CHANNELS), dtype=float)
    intercept_sum = 0.0

    for fold, (train_idx, test_idx) in enumerate(splitter.split(data, labels)):
        fitted = _fold_model(data, labels, train_idx, test_idx, params.penalty)
        weight_sum += fitted["weights"]
        intercept_sum += fitted["intercept"]
        fold_diagnostics.append({
            "fold": fold,
            "train_rows": int(len(train_idx)),
            "held_out_rows": int(len(test_idx)),
            "standardized_weights": dict(zip(CHANNELS, (number(w) for w in fitted["weights"]))),
            "margin_intercept": number(fitted["intercept"]),
        })
        for position, disc_index in enumerate(test_idx):
            score = float(fitted["scores"][position])
            oof_scores[disc_index] = score
            oof_predictions[disc_index] = int(score >= 0)
            fold_index[disc_index] = fold
            scaled_by_disc[disc_index] = fitted["scaled"][position]
            weights_by_disc[disc_index] = fitted["weights"]

    records = []
    for index, row in enumerate(canonical):
        score = oof_scores[index]
        scaled = scaled_by_disc[index]
        weights = weights_by_disc[index]
        records.append({
            "id": row["id"],
            "compatibility_margin": number(score),
            "probe_route": "bulk_reader" if score >= BULK_MARGIN else "reference_probe",
            "measured_accepted": int(labels[index]),
            "largest_margin_contributor": CHANNELS[int(np.argmax(np.abs(scaled * weights)))],
            "review": bool(score < BULK_MARGIN or labels[index] == 0),
            "fold": int(fold_index[index]),
        })

    return {
        "metrics": {
            "balanced_accuracy": number(balanced_accuracy_score(labels, oof_predictions)),
            "bulk_release_count": int(np.count_nonzero(oof_scores >= BULK_MARGIN)),
            "marginal_probe_count": int(np.count_nonzero(np.abs(oof_scores) < BULK_MARGIN)),
            "out_of_fold_discs": int(len(canonical)),
            "evaluation_folds": int(n_splits),
        },
        "diagnostics": {
            # Descriptive mean fold coefficients; each record's contributor is
            # taken from the exact fold model that excluded that disc.
            "standardized_weights": dict(
                zip(CHANNELS, (number(w) for w in weight_sum / n_splits))),
            "margin_intercept": number(intercept_sum / n_splits),
            "held_out_confusion_matrix": confusion_matrix(
                labels, oof_predictions, labels=[0, 1]).tolist(),
            "bulk_read_minimum_margin": BULK_MARGIN,
            "evaluation": {
                "scheme": "deterministic_stratified_out_of_fold_cv",
                "canonical_order": "id_ascending",
                "folds": int(n_splits),
                "fold_seed": FOLD_SEED,
                "model_seed": MODEL_SEED,
                "score_scope": "balanced_accuracy_over_discs_scored_without_their_own_fit",
                "basis_scope": "per_disc_margin_and_contributor_from_the_fold_excluding_it",
            },
            "fold_models": fold_diagnostics,
        },
        "records": records,
    }
