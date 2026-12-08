"""Importer registry. Importing this package registers the built-in importers."""

from mlverify.data.importers.base import (
    IMPORTERS,
    Importer,
    ImportResult,
    ImportSpec,
    finalize_import,
    get_importer,
    register_importer,
)
from mlverify.data.importers.coco import CocoImporter
from mlverify.data.importers.csv_boxes import CsvBoxesImporter
from mlverify.data.importers.dicom import DicomImporter
from mlverify.data.importers.image_csv import ImageCsvImporter
from mlverify.data.importers.imagefolder import ImageFolderImporter
from mlverify.data.importers.jsonl import JsonlImporter
from mlverify.data.importers.yolo import YoloImporter

register_importer(JsonlImporter())
register_importer(CsvBoxesImporter())
register_importer(CocoImporter())
register_importer(YoloImporter())
register_importer(ImageFolderImporter())
register_importer(ImageCsvImporter())
register_importer(DicomImporter())

__all__ = [
    "IMPORTERS",
    "CocoImporter",
    "CsvBoxesImporter",
    "DicomImporter",
    "ImageCsvImporter",
    "ImageFolderImporter",
    "Importer",
    "ImportResult",
    "ImportSpec",
    "JsonlImporter",
    "YoloImporter",
    "finalize_import",
    "get_importer",
    "register_importer",
]
