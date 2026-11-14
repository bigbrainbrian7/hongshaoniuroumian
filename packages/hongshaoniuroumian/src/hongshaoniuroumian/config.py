"""The model config file, shared by training and serving."""

import json
from dataclasses import dataclass, fields
from pathlib import Path

# Events of context the model sees before predicting the next one. Training and serving must agree.
WINDOW_SIZE = 100

# Length of an event's parameter vector (sin/cos of month, day, hour, minute, second).
PARAMETER_DIM = 10

PATH_FIELDS = ("input_file", "miner_state", "best_weights", "final_weights")


@dataclass
class TrainConfig:
    input_file: Path
    miner_state: Path
    best_weights: Path
    final_weights: Path
    epochs: int = 10
    hidden_size: int = 128
    num_layers: int = 2
    dropout: float = 0.2
    train_batch_size: int = 32
    evaluation_batch_size: int = 128
    learning_rate: float = 3e-4
    weight_decay: float = 1e-2
    max_grad_norm: float = 1.0
    early_stopping_patience: int = 3
    min_validation_improvement: float = 1e-4
    parameter_loss_weight: float = 0.25
    seed: int = 42

    def __post_init__(self) -> None:
        for name in PATH_FIELDS:
            setattr(self, name, Path(getattr(self, name)))

    @classmethod
    def from_json(cls, path: str | Path) -> "TrainConfig":
        """Load a config file. Relative paths in it are resolved against the file's folder.

        Only the four paths are required; any other field may be set to override its default.
        """
        path = Path(path).resolve()
        values = json.loads(path.read_text())
        unknown = set(values) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown keys in {path}: {sorted(unknown)}")
        for name in PATH_FIELDS:
            if name in values:
                values[name] = path.parent / values[name]
        return cls(**values)
