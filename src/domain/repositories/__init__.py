"""Repository interfaces (abstractions)"""
from .clip_repository import ClipRepository, RepositoryError, ClipUnavailableError

__all__ = ["ClipRepository", "RepositoryError", "ClipUnavailableError"]
