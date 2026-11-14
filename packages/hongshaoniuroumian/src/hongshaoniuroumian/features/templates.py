"""Drain3 template mining and matching."""

from collections.abc import Iterable
from pathlib import Path

import torch
import torch.nn.functional as F
from drain3 import TemplateMiner
from drain3.file_persistence import FilePersistence
from drain3.template_miner_config import TemplateMinerConfig

from .encoders import TemplateEncoder
from .parsing import postprocess, preprocess

DRAIN3_CONFIG = Path(__file__).with_name("drain3.ini")


def open_miner(state_path: str | Path) -> TemplateMiner:
    """A Drain3 miner persisted at state_path. A missing file gives an empty miner that saves there."""
    config = TemplateMinerConfig()
    config.load(str(DRAIN3_CONFIG))
    return TemplateMiner(FilePersistence(str(state_path)), config)


class Drain:
    """Fits Drain3 on training logs and matches new messages to its templates.

    With a template encoder, a message that matches no template exactly is assigned
    the known template whose BERT embedding is closest (matched_by_similarity).
    """

    def __init__(
        self,
        miner: TemplateMiner,
        persistence_path: str | Path,
        template_encoder: TemplateEncoder | None = None,
    ) -> None:
        self.miner = miner
        self.persistence_path = Path(persistence_path)
        self.templates: dict[int, str]
        self.template_encoder = template_encoder
        self.template_vectors: dict[int, torch.Tensor] | None = None

    def build_miner(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.miner.add_log_message(line)

    def get_templates(self) -> dict[int, str]:
        return self.templates

    def set_template_vectors(self, vectors: dict[int, torch.Tensor]) -> None:
        """Reuse already computed template embeddings for nearest-template matching."""
        self.template_vectors = vectors

    def match_line(self, line: str) -> dict | None:
        result = self.miner.match(line)
        if result is None:
            if self.template_encoder:
                if self.template_vectors is None:
                    self.template_vectors = {
                        template_id: vector.cpu()
                        for template_id, vector in self.template_encoder.encode_templates(
                            self.templates
                        ).items()
                    }

                template_ids = list(self.template_vectors)
                template_matrix = torch.stack(
                    [self.template_vectors[template_id] for template_id in template_ids]
                )
                vector = self.template_encoder.encode([postprocess(line)])[0].cpu()
                similarities = F.cosine_similarity(
                    template_matrix,
                    vector.unsqueeze(0),
                    dim=1,
                )
                best_index = int(similarities.argmax().item())
                template_id = template_ids[best_index]
                return {
                    "template_id": template_id,
                    "template": self.templates[template_id],
                    "parameters": [],
                    "matched_by_similarity": True,
                    "matched_template_similarity": similarities[best_index].item(),
                }
            else:
                return None

        template = result.get_template()
        parameters = [
            param.value
            for param in self.miner.extract_parameters(template, line) or []
        ]
        return {
            "template_id": result.cluster_id,
            "template": template,
            "parameters": parameters,
        }

    def build_dataset(self, logs: Iterable[str]) -> list[dict]:
        """Fit the miner on logs if it has no saved state, then match every log line.

        Called with no logs, this only loads the known templates.
        """
        processed_logs = [preprocess(line) for line in logs]

        if not self.persistence_path.is_file():
            self.build_miner(log["message"] for log in processed_logs)
        self.templates = {
            int(cluster.cluster_id): postprocess(cluster.get_template())
            for cluster in self.miner.drain.clusters
        }

        dataset = []
        for log in processed_logs:
            match = self.match_line(log["message"])
            if match is None:
                print("didn't match to any template")
                continue
            match["template"] = self.templates[match["template_id"]]
            match["parameters"] = log["parameters"] + match["parameters"]
            dataset.append(match)

        return dataset
