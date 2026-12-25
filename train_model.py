"""Train the visible-water photo model and report honest scores.

Put photos in dataset/water and dataset/no_water (JPG, PNG or WebP), then run:

    python train_model.py

25% of the photos are held back and never used for training. Precision and
recall are measured on those held-back photos, and the saved model is exactly
the one that was scored. Restart the app afterwards.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
from PIL import Image
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_score, recall_score
from sklearn.model_selection import train_test_split

from aquaguard.vision import CARD_PATH, MODEL_PATH, features, to_rgb

DATASET = Path(__file__).resolve().parent / "dataset"
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MIN_PER_CLASS = 10
GOOD_PER_CLASS = 150


def load(folder, label):
    X, y, skipped = [], [], 0
    for path in sorted((DATASET / folder).iterdir()):
        if path.suffix.lower() not in EXTENSIONS:
            continue
        try:
            with Image.open(path) as img:
                X.append(features(to_rgb(img)))
                y.append(label)
        except Exception:
            skipped += 1
    if skipped:
        print(f"  skipped {skipped} unreadable file(s) in {folder}/")
    return X, y


def main():
    Xw, yw = load("water", 1)
    Xd, yd = load("no_water", 0)
    print(f"Photos found: {len(Xw)} with water, {len(Xd)} without.")
    if min(len(Xw), len(Xd)) < MIN_PER_CLASS:
        sys.exit(f"Need at least {MIN_PER_CLASS} photos in each folder to train. "
                 f"Aim for {GOOD_PER_CLASS} or more, from many different streets.")
    if min(len(Xw), len(Xd)) < GOOD_PER_CLASS:
        print(f"Warning: fewer than {GOOD_PER_CLASS} photos per class. Scores will be unreliable.")

    X, y = np.array(Xw + Xd), np.array(yw + yd)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, stratify=y, random_state=42)
    model = RandomForestClassifier(n_estimators=300, class_weight="balanced",
                                   random_state=42, n_jobs=-1)
    model.fit(X_train, y_train)
    pred = model.predict(X_test)

    precision = precision_score(y_test, pred, zero_division=0)
    recall = recall_score(y_test, pred, zero_division=0)
    tn, fp, fn, tp = confusion_matrix(y_test, pred, labels=[0, 1]).ravel()
    print(f"\nScored on {len(y_test)} held-out photos never used in training:")
    print(f"  Precision {precision:.2f}  (of photos flagged 'water', share that really had water)")
    print(f"  Recall    {recall:.2f}  (of photos with water, share the model found)")
    print(f"  Confusion: {tp} water found, {fn} water missed, {fp} false alarms, {tn} dry correct")

    joblib.dump(model, MODEL_PATH)
    CARD_PATH.write_text(json.dumps({
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "model": "RandomForest(300 trees) on 98 colour, edge and brightness features",
        "n_train": int(len(y_train)), "n_test": int(len(y_test)),
        "n_water": len(yw), "n_no_water": len(yd),
        "precision": round(float(precision), 4), "recall": round(float(recall), 4),
        "confusion": {"tp": int(tp), "fn": int(fn), "fp": int(fp), "tn": int(tn)},
    }, indent=2), encoding="utf-8")
    print(f"\nSaved {MODEL_PATH.name} and {CARD_PATH.name}. Restart the app to use the model.")


if __name__ == "__main__":
    main()
