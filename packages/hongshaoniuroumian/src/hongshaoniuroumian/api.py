"""Public interface: train from a config file, or load a trained model and score log lines.

    import hongshaoniuroumian as hsn

    hsn.fit("train.json")                 # train; writes weights + Drain3 state
    model = hsn.load("train.json")        # load those artifacts for serving
    model.score(line)                     # stateful: keeps its own window
    model.score_window(history, line)     # stateless: caller sends the window

See packages/hongshaoniuroumian/README.md for the full contract.
"""

from collections.abc import Sequence
from pathlib import Path

import torch

from .config import WINDOW_SIZE, TrainConfig
from .features.featurizer import Event, Featurizer, LogParseError
from .predictor.predictor import Predictor
from .training.train import TrainResult, make_progress_bar, train
from .window import Window

ConfigLike = str | Path | TrainConfig

__all__ = ["AnomalyModel", "LogParseError", "fit", "load"]


def _config(config: ConfigLike) -> TrainConfig:
    return config if isinstance(config, TrainConfig) else TrainConfig.from_json(config)


def fit(config: ConfigLike, *, progress: bool = True) -> TrainResult:
    """Train a model as described by a config file (or TrainConfig).

    Fits Drain3 if config.miner_state does not exist yet, then writes
    config.best_weights and config.final_weights.
    """
    config = _config(config)
    return train(config, progress=make_progress_bar(config.epochs) if progress else None)


def load(config: ConfigLike, *, weights: str = "best") -> "AnomalyModel":
    """Load a trained model for serving, using the same config file it was trained with.

    weights is "best" (lowest validation loss) or "final" (last epoch).
    """
    config = _config(config)
    if weights not in ("best", "final"):
        raise ValueError('weights must be "best" or "final"')
    return AnomalyModel.from_files(
        config.best_weights if weights == "best" else config.final_weights,
        config.miner_state,
        hidden_size=config.hidden_size,
        num_layers=config.num_layers,
        dropout=config.dropout,
    )


class AnomalyModel:
    """A trained model ready to score log lines: Featurizer + Predictor + a Window.

    Results are JSON-ready dicts.
    """

    def __init__(self, featurizer: Featurizer, predictor: Predictor) -> None:
        self.featurizer = featurizer
        self.predictor = predictor
        self._window = Window(WINDOW_SIZE)

    @classmethod
    def from_files(
        cls,
        weights: str | Path,
        miner_state: str | Path,
        *,
        hidden_size: int = 128,
        num_layers: int = 2,
        dropout: float = 0.2,
        device: torch.device | None = None,
    ) -> "AnomalyModel":
        """Load from explicit artifact paths, for deployments without the training config.

        The keyword settings must match the ones the weights were trained with.
        """
        if not Path(weights).is_file():
            raise FileNotFoundError(f"model weights not found: {weights}")
        featurizer = Featurizer.from_miner_state(miner_state, device=device)
        predictor = Predictor.from_weights(
            weights,
            template_dim=featurizer.template_dim,
            hidden_size=hidden_size,
            num_layers=num_layers,
            dropout=dropout,
            device=device,
        )
        return cls(featurizer, predictor)

    @property
    def window_size(self) -> int:
        return WINDOW_SIZE

    @property
    def templates(self) -> dict[int, str]:
        """Known Drain3 templates by ID."""
        return self.featurizer.templates

    def score(self, line: str) -> dict:
        """Score a line against the lines this model has already seen, then remember it.

        The first window_size lines only fill the window and return scored=False.
        Raises LogParseError for an unparseable line, which is not added to the window.
        """
        event = self.featurizer.featurize(line)
        similarities = None
        if self._window.full:
            similarities = self.predictor.score(
                self._window.templates,
                self._window.parameters,
                event.template_vector,
                event.parameter_vector,
            )
        self._window.append(event.template_vector, event.parameter_vector)
        return _result(event, similarities)

    def score_window(self, history: Sequence[str], line: str) -> dict:
        """Score a line given the raw lines before it, without keeping any state.

        Only the last window_size lines of history are used. With fewer, the
        line is parsed but not scored (scored=False).
        """
        event = self.featurizer.featurize(line)
        if len(history) < WINDOW_SIZE:
            return _result(event, None)

        past = [self.featurizer.featurize(previous) for previous in history[-WINDOW_SIZE:]]
        similarities = self.predictor.score(
            [previous.template_vector for previous in past],
            [previous.parameter_vector for previous in past],
            event.template_vector,
            event.parameter_vector,
        )
        return _result(event, similarities)

    def reset(self) -> None:
        """Forget the window used by score(), e.g. when switching to another host's logs."""
        self._window.clear()


def _result(event: Event, similarities: tuple[float, float] | None) -> dict:
    template_similarity, parameter_similarity = similarities or (1.0, 1.0)
    result = {
        "template_id": event.template_id,
        "template": event.template,
        "template_similarity": template_similarity,
        "parameter_similarity": parameter_similarity,
        "scored": similarities is not None,
    }
    if event.matched_by_similarity:
        result["matched_by_similarity"] = True
        result["matched_template_similarity"] = event.matched_template_similarity
    return result
