"""Training layer: wrap any training command, record its identity, keep checkpoints backed up."""

from mlverify.train.reader import MaterializedReader, Record
from mlverify.train.session import Session

__all__ = ["MaterializedReader", "Record", "Session"]
