"""Raw sshd line -> template ID and vectors. The stream-processing half of the scorer."""

from dataclasses import dataclass
from pathlib import Path

import torch

from .encoders import ParameterEncoder, TemplateEncoder
from .parsing import preprocess
from .templates import Drain, open_miner


class LogParseError(ValueError):
    """A log line could not be parsed or matched to a template."""


@dataclass(frozen=True)
class Event:
    """One featurized log line."""

    template_id: int
    template: str
    template_vector: torch.Tensor
    parameter_vector: torch.Tensor
    matched_by_similarity: bool = False
    matched_template_similarity: float | None = None


class Featurizer:
    """Parses lines, matches them to Drain3 templates and returns their vectors. Keeps no history."""

    def __init__(self, drain: Drain, template_vectors: dict[int, torch.Tensor]) -> None:
        self._drain = drain
        self.template_vectors = template_vectors
        self._parameter_encoder = ParameterEncoder()

    @classmethod
    def from_miner_state(
        cls,
        miner_state: str | Path,
        device: torch.device | None = None,
    ) -> "Featurizer":
        """Load a trained Drain3 state and embed its templates with BERT (slow: do it once)."""
        miner_state = Path(miner_state)
        if not miner_state.is_file():
            # Without this check Drain3 silently starts from an empty template miner.
            raise FileNotFoundError(f"Drain3 miner state not found: {miner_state}")
        device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")

        encoder = TemplateEncoder(device=device)
        drain = Drain(open_miner(miner_state), miner_state, encoder)
        drain.build_dataset(())
        templates = drain.get_templates()
        if not templates:
            raise ValueError(f"Drain3 miner state has no templates: {miner_state}")

        template_vectors = {
            template_id: vector.cpu()
            for template_id, vector in encoder.encode_templates(templates).items()
        }
        drain.set_template_vectors(template_vectors)
        return cls(drain, template_vectors)

    @property
    def templates(self) -> dict[int, str]:
        """Known templates by ID."""
        return self._drain.get_templates()

    @property
    def template_dim(self) -> int:
        return next(iter(self.template_vectors.values())).shape[0]

    def featurize(self, line: str) -> Event:
        """Featurize one raw log line. Raises LogParseError if it can't be matched to a template."""
        processed = preprocess(line)
        if not processed:
            raise LogParseError(f"could not parse log line: {line!r}")
        match = self._drain.match_line(processed["message"])
        if match is None:
            raise LogParseError(f"no template matches log line: {line!r}")

        template_id = match["template_id"]
        return Event(
            template_id=template_id,
            template=self.templates[template_id],
            template_vector=self.template_vectors[template_id],
            parameter_vector=self._parameter_encoder.encode(
                processed["parameters"] + match["parameters"]
            ),
            matched_by_similarity=match.get("matched_by_similarity", False),
            matched_template_similarity=match.get("matched_template_similarity"),
        )
