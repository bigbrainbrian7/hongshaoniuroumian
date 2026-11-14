"""Turn templates and parameters into vectors."""

import math
import re
from datetime import datetime
from enum import StrEnum

import torch
from transformers import AutoModel, AutoTokenizer

from ..config import PARAMETER_DIM


class TemplateEncoder:
    """BERT embedding of Drain3 templates (wildcards removed, similarity-weighted token mean)."""

    def __init__(
        self,
        model_name: str = "bert-base-uncased",
        device: torch.device | None = None,
        max_length: int = 128,
    ):
        self.device = device or torch.device(
            "cuda" if torch.cuda.is_available() else "cpu"
        )
        self.max_length = max_length
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name).to(self.device)
        self.model.eval()

        for parameter in self.model.parameters():
            parameter.requires_grad = False

    def encode(self, templates: list[str]) -> torch.Tensor:
        """Embed a batch of templates or raw messages; returns [len(templates), hidden]."""
        normalized_templates = [
            template.replace("<*>", "")
            for template in templates
        ]
        tokens = self.tokenizer(
            normalized_templates,
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
            return_special_tokens_mask=True,
        ).to(self.device)

        with torch.no_grad():
            token_vectors = self.model(
                input_ids=tokens["input_ids"],
                attention_mask=tokens["attention_mask"],
            ).last_hidden_state

        template_vectors = []
        for vector, attention_mask, special_tokens_mask in zip(
            token_vectors,
            tokens["attention_mask"],
            tokens["special_tokens_mask"],
        ):
            word_vectors = vector[(attention_mask == 1) & (special_tokens_mask == 0)]
            if len(word_vectors) == 1:
                template_vectors.append(word_vectors[0])
                continue

            normalized_words = torch.nn.functional.normalize(word_vectors, dim=1)
            similarities = normalized_words @ normalized_words.T
            similarities.fill_diagonal_(0)
            weights = similarities.sum(dim=1) / (len(word_vectors) - 1)
            template_vectors.append((weights.unsqueeze(1) * word_vectors).mean(dim=0))

        return torch.stack(template_vectors)

    def encode_templates(self, templates: dict[int, str]) -> dict[int, torch.Tensor]:
        """Embed templates keyed by Drain3 ID (IDs are kept, so one-based IDs stay aligned)."""
        template_ids = list(templates)
        vectors = self.encode([templates[template_id] for template_id in template_ids])
        return dict(zip(template_ids, vectors))


NUMBER_PATTERN = re.compile(
    r"^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"
)

TIME_FORMATS = (
    "%b %d %H:%M:%S",
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
)


class ParameterType(StrEnum):
    TIME = "time"
    NUMBER = "number"
    OTHER = "other"


def is_time(value: str) -> bool:
    return parse_time(value) is not None


def parse_time(value: str) -> datetime | None:
    for time_format in TIME_FORMATS:
        try:
            return datetime.strptime(value, time_format)
        except ValueError:
            continue
    return None


def classify_parameter(value: str) -> ParameterType:
    value = str(value).strip()

    if is_time(value):
        return ParameterType.TIME
    if NUMBER_PATTERN.fullmatch(value):
        return ParameterType.NUMBER
    return ParameterType.OTHER


class ParameterEncoder:
    """Encodes an event's parameters; currently its timestamp as sin/cos of month..second."""

    EMBEDDING_DIM = PARAMETER_DIM

    def encode(self, parameters: list[str]) -> torch.Tensor:
        for parameter in parameters:
            parameter_type = classify_parameter(parameter)
            if parameter_type is ParameterType.TIME:
                return self.encode_time(parameter)

        # in the case no time (doesnt match syslog format like boot process) something abnormal has happened either way. so we can just have goofy parameter vector
        return torch.zeros(self.EMBEDDING_DIM)

    def encode_time(self, value: str) -> torch.Tensor:
        parsed = parse_time(str(value).strip())
        if parsed is None:
            raise ValueError(f"Unsupported time parameter: {value!r}")

        units = (
            (parsed.month, 12),
            (parsed.day, 31),
            (parsed.hour, 24),
            (parsed.minute, 60),
            (parsed.second, 60),
        )
        vector = []
        for unit, maximum in units:
            angle = 2 * math.pi * unit / maximum
            vector.extend((math.sin(angle), math.cos(angle)))

        return torch.tensor(vector, dtype=torch.float32)
