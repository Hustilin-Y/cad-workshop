"""Archetypes: whole parts composed from the style toolkit."""

from cadlib.style.archetypes.cantilever import CantileverSpec, cantilever, cantilever_for_load
from cadlib.style.archetypes.hanger import EndProfile, HangerSpec, hanger_kit, hanger_piece
from cadlib.style.archetypes.types import Archetype, Kit, Load, Piece, Support, Tunable

__all__ = [
    "Archetype", "CantileverSpec", "EndProfile", "HangerSpec", "Kit", "Load", "Piece", "Support", "Tunable",
    "cantilever", "cantilever_for_load", "hanger_kit", "hanger_piece",
]
