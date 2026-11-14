"""Training: build the dataset from a raw log, train the BiLSTM, save weights.

Use hongshaoniuroumian.fit(config) rather than calling train() directly.
"""

import pprint
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import torch
from torch.utils.data import DataLoader

from ..config import TrainConfig
from ..features.encoders import ParameterEncoder, TemplateEncoder
from ..features.parsing import get_logs
from ..features.templates import Drain, open_miner
from ..predictor.model import SequenceEncoder
from .dataset import LogDataset, split_dataset


@dataclass
class TrainResult:
    train_losses: list[float] = field(default_factory=list)
    validation_losses: list[float] = field(default_factory=list)
    best_validation_loss: float = float("inf")
    test_loss: float | None = None
    stopped_early: bool = False

    @property
    def epochs_run(self) -> int:
        return len(self.train_losses)


def build_drain(miner_state: Path) -> Drain:
    """Create the Drain3 wrapper. The miner is fitted on the training logs if miner_state does not exist yet."""
    return Drain(open_miner(miner_state), miner_state)


def build_dataset(
    drain: Drain,
    input_file: Path,
    device: torch.device,
) -> tuple[LogDataset, int]:
    """Parse and embed the training logs. Returns the dataset and the template embedding size."""
    logs = drain.build_dataset(get_logs(str(input_file)))
    templates = drain.get_templates()
    pprint.pprint(templates)

    encoder = TemplateEncoder(device=device)
    template_vectors = {
        template_id: vector.cpu()
        for template_id, vector in encoder.encode_templates(templates).items()
    }
    template_dim = next(iter(template_vectors.values())).shape[0]
    return LogDataset(logs, template_vectors), template_dim


def build_model(config: TrainConfig, template_dim: int) -> SequenceEncoder:
    return SequenceEncoder(
        template_dim,
        ParameterEncoder.EMBEDDING_DIM,
        template_hidden_size=config.hidden_size,
        num_layers=config.num_layers,
        dropout=config.dropout,
    )


def batch_loss(
    model: SequenceEncoder,
    batch,
    loss_fn: torch.nn.CosineEmbeddingLoss,
    parameter_loss_weight: float,
    device: torch.device,
) -> torch.Tensor:
    """Weighted template + parameter cosine loss for one batch."""
    inputs, targets = batch
    input_templates, input_parameters = (t.to(device, non_blocking=True) for t in inputs)
    target_templates, target_parameters = (t.to(device, non_blocking=True) for t in targets)

    predicted_templates, predicted_parameters = model(input_templates, input_parameters)
    cosine_target = torch.ones(predicted_templates.shape[0], device=predicted_templates.device)

    template_loss = loss_fn(predicted_templates, target_templates, cosine_target)
    parameter_loss = loss_fn(predicted_parameters, target_parameters, cosine_target)
    return template_loss + parameter_loss_weight * parameter_loss


def evaluate(
    model: SequenceEncoder,
    dataloader: DataLoader,
    loss_fn: torch.nn.CosineEmbeddingLoss,
    parameter_loss_weight: float,
    device: torch.device,
    max_batches: int | None = None,
) -> float:
    """Mean loss over a dataloader, without gradient updates."""
    model.eval()
    total = 0.0
    batches = 0
    with torch.no_grad():
        for batch_index, batch in enumerate(dataloader):
            if max_batches is not None and batch_index == max_batches:
                break
            total += batch_loss(model, batch, loss_fn, parameter_loss_weight, device).item()
            batches += 1
    return total / batches if batches else 0.0


def train(
    config: TrainConfig,
    device: torch.device | None = None,
    progress: Callable[[int, int, int, float, float], None] | None = None,
) -> TrainResult:
    """Fit Drain3 (if needed), train the model, save the best and final weights, and report test loss.

    progress, if given, is called after each batch as progress(epoch, batch, total_batches, start_time, loss).
    Pass make_progress_bar(config.epochs) for a terminal progress bar.
    """
    device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if not config.input_file.is_file():
        raise FileNotFoundError(f"input log file does not exist: {config.input_file}")
    for output_path in (config.miner_state, config.best_weights, config.final_weights):
        output_path.parent.mkdir(parents=True, exist_ok=True)

    torch.manual_seed(config.seed)

    drain = build_drain(config.miner_state)
    dataset, template_dim = build_dataset(drain, config.input_file, device)
    train_logs, val_logs, test_logs = split_dataset(dataset)

    pin_memory = device.type == "cuda"
    train_loader = DataLoader(
        train_logs, batch_size=config.train_batch_size, shuffle=True, pin_memory=pin_memory
    )
    val_loader = DataLoader(val_logs, batch_size=config.evaluation_batch_size, pin_memory=pin_memory)
    test_loader = DataLoader(test_logs, batch_size=config.evaluation_batch_size, pin_memory=pin_memory)

    model = build_model(config, template_dim).to(device)
    loss_fn = torch.nn.CosineEmbeddingLoss()
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer,
        T_max=config.epochs * len(train_loader),
        eta_min=config.learning_rate / 100,
    )

    result = TrainResult()
    epochs_without_improvement = 0

    for epoch in range(config.epochs):
        model.train()
        total_loss = 0.0
        epoch_start_time = time.monotonic()
        for batch_index, batch in enumerate(train_loader):
            optimizer.zero_grad(set_to_none=True)
            loss = batch_loss(model, batch, loss_fn, config.parameter_loss_weight, device)
            loss.backward()
            grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), config.max_grad_norm)
            optimizer.step()
            scheduler.step()

            total_loss += loss.item()
            if progress:
                progress(epoch, batch_index + 1, len(train_loader), epoch_start_time, loss.item())

        epoch_loss = total_loss / len(train_loader)
        validation_loss = evaluate(model, val_loader, loss_fn, config.parameter_loss_weight, device)

        if progress:
            print()
        print({
            "loss": f"{epoch_loss:.4f}",
            "grad_norm": f"{grad_norm:.4f}",
            "learning_rate": f"{optimizer.param_groups[0]['lr']:.2e}",
            "epoch": f"{epoch + 1:.4f}",
        })
        print({"eval_loss": f"{validation_loss:.4f}", "epoch": f"{epoch + 1:.4f}"})

        result.train_losses.append(epoch_loss)
        result.validation_losses.append(validation_loss)

        if validation_loss < result.best_validation_loss - config.min_validation_improvement:
            result.best_validation_loss = validation_loss
            epochs_without_improvement = 0
            torch.save(model.state_dict(), config.best_weights)
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= config.early_stopping_patience:
                print({"early_stopping": True, "epoch": f"{epoch + 1:.4f}"})
                result.stopped_early = True
                break

    torch.save(model.state_dict(), config.final_weights)
    model.load_state_dict(
        torch.load(config.best_weights, weights_only=True, map_location=device)
    )
    result.test_loss = evaluate(model, test_loader, loss_fn, config.parameter_loss_weight, device)
    print(f"Test loss: {result.test_loss:.4f}")
    return result


def format_duration(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02d}"


def make_progress_bar(epochs: int) -> Callable[[int, int, int, float, float], None]:
    """Terminal progress bar for train(progress=...)."""

    def print_progress(epoch, batch, total_batches, start_time, loss):
        fraction = batch / total_batches
        width = 30
        completed = int(fraction * width)
        bar = "█" * completed + " " * (width - completed)
        elapsed = time.monotonic() - start_time
        rate = batch / elapsed if elapsed else 0.0
        remaining = (total_batches - batch) / rate if rate else 0.0
        print(
            f"\r{epoch + 1}/{epochs} {fraction:3.0%}|{bar}| "
            f"{batch}/{total_batches} "
            f"[{format_duration(elapsed)}<{format_duration(remaining)}, "
            f"{rate:.2f}it/s, loss={loss:.4f}]\033[K",
            end="",
            flush=True,
        )

    return print_progress
