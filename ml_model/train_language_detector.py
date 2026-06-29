import pandas as pd
import joblib

from sklearn.pipeline import Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC

df = pd.read_csv("datasets/language_detection.csv")

pipeline = Pipeline([
    (
        "tfidf",
        TfidfVectorizer(
            analyzer="char",
            ngram_range=(2,5),
            lowercase=True
        )
    ),
    (
        "classifier",
        LinearSVC()
    )
])

pipeline.fit(df["text"], df["label"])

joblib.dump(
    pipeline,
    "ml_model/models/language_detector.joblib"
)

print("Done.")