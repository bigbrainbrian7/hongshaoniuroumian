"""The rolling window of past events for one stream (one host)."""

from collections import deque

import torch

from .config import WINDOW_SIZE


class Window:
    """The last `size` events' vectors, oldest first."""

    def __init__(self, size: int = WINDOW_SIZE) -> None:
        self.size = size
        self.templates: deque[torch.Tensor] = deque(maxlen=size)
        self.parameters: deque[torch.Tensor] = deque(maxlen=size)

    def __len__(self) -> int:
        return len(self.templates)

    @property
    def full(self) -> bool:
        """True once the window holds enough events for a prediction."""
        return len(self.templates) == self.size

    def append(self, template_vector: torch.Tensor, parameter_vector: torch.Tensor) -> None:
        self.templates.append(template_vector)
        self.parameters.append(parameter_vector)

    def clear(self) -> None:
        self.templates.clear()
        self.parameters.clear()
