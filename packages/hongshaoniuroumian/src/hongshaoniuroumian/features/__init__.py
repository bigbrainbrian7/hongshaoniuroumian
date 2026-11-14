"""Raw log line -> template ID and vectors (parsing, Drain3, BERT, parameter encoding)."""

from .featurizer import Event, Featurizer, LogParseError

__all__ = ["Event", "Featurizer", "LogParseError"]
