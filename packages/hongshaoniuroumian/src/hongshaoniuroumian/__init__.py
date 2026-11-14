"""Unsupervised anomaly detection for OpenSSH logs with Drain3, BERT and a BiLSTM.

    import hongshaoniuroumian as hsn

    hsn.fit("train.json")             # train from a config file
    model = hsn.load("train.json")    # serve the trained model
    model.score(line)

For split deployments (featurize in one process, predict in another) use
Featurizer, Window and Predictor directly. See packages/hongshaoniuroumian/README.md.
"""

import importlib

# Exports are imported on first use, so importing one part (e.g. hongshaoniuroumian.predictor
# on an inference server) does not load the others' dependencies (BERT, Drain3).
_EXPORTS = {
    "AnomalyModel": ".api",
    "fit": ".api",
    "load": ".api",
    "TrainConfig": ".config",
    "WINDOW_SIZE": ".config",
    "Event": ".features",
    "Featurizer": ".features",
    "LogParseError": ".features",
    "Predictor": ".predictor",
    "TrainResult": ".training",
    "Window": ".window",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(_EXPORTS[name], __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
