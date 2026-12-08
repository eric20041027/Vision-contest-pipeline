"""Materialize: decode views once into a portable npy / png cache (spec §6.3, §15.4)."""

from mlverify.data.materialize.base import MODES, MaterializeResult, MaterializeSpec
from mlverify.data.materialize.decoders import DECODERS, Decoded, Decoder, decoder_for, get_decoder
from mlverify.data.materialize.run import materialize

__all__ = [
    "DECODERS",
    "Decoded",
    "Decoder",
    "MODES",
    "MaterializeResult",
    "MaterializeSpec",
    "decoder_for",
    "get_decoder",
    "materialize",
]
