"""Models representing a Praat TextGrid file in memory.

Mirrors the structure of the TextGrid "long" serialization format:
a grid holds tiers, and a tier is
either a list of labelled intervals (interval tier)
or a list of labelled instants (point tier).
"""

from pydantic import SerializeAsAny

from trsproc.models.base import TrsprocModel


class TextGridError(Exception):
    """Base class for errors raised while handling TextGrid files."""


class TextGridParseError(TextGridError):
    """Raised when a TextGrid file cannot be parsed."""


class MissingTierError(TextGridError):
    """Raised when a tier required by a conversion is absent from a TextGrid file."""


class TextGridInterval(TrsprocModel):
    """A labelled time span of an interval tier."""

    xmin: float
    xmax: float
    text: str = ""

    @property
    def duration(self) -> float:
        return self.xmax - self.xmin


class TextGridPoint(TrsprocModel):
    """A labelled instant of a point tier."""

    number: float
    mark: str = ""


class TextGridTier(TrsprocModel):
    """Attributes shared by every tier type."""

    name: str = ""
    xmin: float = 0.0
    xmax: float = 0.0


class IntervalTier(TextGridTier):
    """A tier made of consecutive labelled intervals."""

    intervals: list[TextGridInterval] = []

    @property
    def size(self) -> int:
        return len(self.intervals)


class PointTier(TextGridTier):
    """A tier made of labelled instants."""

    points: list[TextGridPoint] = []

    @property
    def size(self) -> int:
        return len(self.points)


class TextGrid(TrsprocModel):
    """In-memory representation of a Praat TextGrid file."""

    xmin: float = 0.0
    xmax: float = 0.0
    tiers: SerializeAsAny[list[TextGridTier]] = []

    @property
    def size(self) -> int:
        return len(self.tiers)

    def get_tier(self, name: str) -> TextGridTier | None:
        """Return the tier with the given name, or None if there is none."""
        for tier in self.tiers:
            if tier.name == name:
                return tier
        return None

    def get_interval_tier(self, name: str) -> IntervalTier:
        """Return the interval tier with the given name.

        Raises:
            MissingTierError: If no tier bears that name, or if it is not an
                interval tier.
        """
        tier = self.get_tier(name)
        if tier is None:
            raise MissingTierError(
                f"Missing tier {name!r} in TextGrid. Available tiers: "
                f"{[tier.name for tier in self.tiers]}"
            )
        if not isinstance(tier, IntervalTier):
            raise MissingTierError(f"Tier {name!r} is a point tier, expected an interval tier")
        return tier
