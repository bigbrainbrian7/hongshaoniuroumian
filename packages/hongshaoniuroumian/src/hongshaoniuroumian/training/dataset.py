import torch
from torch.utils.data import Dataset, Subset

from ..config import WINDOW_SIZE
from ..features.encoders import ParameterEncoder


class LogDataset(Dataset):
    def __init__(
        self,
        logs: list[dict],
        template_vectors: dict[int, torch.Tensor],
    ):
        self.template_vectors = torch.stack(
            [template_vectors[log["template_id"]] for log in logs],
        )
        parameter_encoder = ParameterEncoder()
        self.parameter_vectors = torch.stack(
            [parameter_encoder.encode(log["parameters"]) for log in logs]
        )

    def __len__(self):
        return max(0, len(self.template_vectors) - WINDOW_SIZE)

    def __getitem__(self, index):
        start = index
        end = start + WINDOW_SIZE
        return (
            self.template_vectors[start:end],
            self.parameter_vectors[start:end],
        ), (
            self.template_vectors[end],
            self.parameter_vectors[end]
        )


def split_dataset(
    dataset: Dataset,
    train_fraction: float = 0.7,
    validation_fraction: float = 0.15,
) -> tuple[Subset, Subset, Subset]:
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be between 0 and 1")
    if not 0 < validation_fraction < 1 - train_fraction:
        raise ValueError("validation_fraction must leave examples for testing")

    total = len(dataset)
    train_end = int(total * train_fraction)
    validation_end = train_end + int(total * validation_fraction)
    training_indices = torch.randperm(validation_end).tolist()

    return (
        Subset(dataset, training_indices[:train_end]),
        Subset(dataset, training_indices[train_end:]),
        Subset(dataset, range(validation_end, total)),
    )
