"""Window of vectors -> similarity scores. The inference half of the scorer; needs only torch."""

from collections.abc import Sequence
from pathlib import Path

import torch
import torch.nn.functional as F

from ..config import PARAMETER_DIM
from .model import SequenceEncoder


class Predictor:
    """Loads the trained BiLSTM and scores an event against the window before it. Keeps no history."""

    def __init__(self, model: SequenceEncoder, device: torch.device) -> None:
        self.model = model
        self.device = device

    @classmethod
    def from_weights(
        cls,
        weights: str | Path,
        *,
        template_dim: int,
        hidden_size: int = 128,
        num_layers: int = 2,
        dropout: float = 0.2,
        device: torch.device | None = None,
    ) -> "Predictor":
        """Load saved weights. The settings must match the ones they were trained with."""
        weights = Path(weights)
        if not weights.is_file():
            raise FileNotFoundError(f"model weights not found: {weights}")
        device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")

        model = SequenceEncoder(
            template_dim,
            PARAMETER_DIM,
            template_hidden_size=hidden_size,
            num_layers=num_layers,
            dropout=dropout,
        ).to(device)
        model.load_state_dict(torch.load(weights, weights_only=True, map_location=device))
        model.eval()
        return cls(model, device)

    def score(
        self,
        template_window: Sequence[torch.Tensor],
        parameter_window: Sequence[torch.Tensor],
        template_vector: torch.Tensor,
        parameter_vector: torch.Tensor,
    ) -> tuple[float, float]:
        """Predict the next event from the window and compare it with the actual one.

        Returns (template_similarity, parameter_similarity); lower means more anomalous.
        """
        input_templates = torch.stack(tuple(template_window)).unsqueeze(0).to(self.device)
        input_parameters = torch.stack(tuple(parameter_window)).unsqueeze(0).to(self.device)
        with torch.no_grad():
            predicted_template, predicted_parameter = self.model(input_templates, input_parameters)

        template_similarity = F.cosine_similarity(
            predicted_template, template_vector.unsqueeze(0).to(self.device)
        ).item()
        parameter_similarity = F.cosine_similarity(
            predicted_parameter, parameter_vector.unsqueeze(0).to(self.device)
        ).item()
        return template_similarity, parameter_similarity
