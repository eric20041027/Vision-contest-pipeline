"""Writer registry. Importing this package registers the built-in writers."""

from mlverify.submit.writers.base import (
    WRITERS,
    WriteContext,
    Writer,
    WriteResult,
    get_writer,
    register_writer,
    writer_for,
)
from mlverify.submit.writers.coco_results import CocoResultsWriter
from mlverify.submit.writers.csv_boxes import CsvBoxesWriter
from mlverify.submit.writers.scores_csv import ScoresCsvWriter

register_writer(ScoresCsvWriter())
register_writer(CocoResultsWriter())
register_writer(CsvBoxesWriter())

__all__ = [
    "WRITERS",
    "CocoResultsWriter",
    "CsvBoxesWriter",
    "ScoresCsvWriter",
    "WriteContext",
    "WriteResult",
    "Writer",
    "get_writer",
    "register_writer",
    "writer_for",
]
