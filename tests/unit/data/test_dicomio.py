from pathlib import Path

import pytest

from helpers import write_dicom_study
from mlverify.core.errors import MLverifyError
from mlverify.data import dicomio
from mlverify.data.dicomio import SliceHeader, read_header, read_headers, sort_slices


def test_read_header_and_sort_by_instance_number(tmp_path):
    files = write_dicom_study(tmp_path, series=1, slices=3)
    headers = read_headers(files, extra=("SeriesDescription", "PatientID"))
    assert all(isinstance(h, SliceHeader) for h in headers)
    h0 = headers[0]
    assert (h0.rows, h0.columns, h0.instance_number) == (16, 16, 3)
    assert h0.tags["SeriesDescription"] == "sag_t2" and h0.tags["PatientID"] == "P1"
    assert h0.tags["TransferSyntaxUID"] == "1.2.840.10008.1.2.1"
    ordered = sort_slices(headers)
    assert [h.instance_number for h in ordered] == [1, 2, 3]
    assert [h.path.name for h in ordered] == [f.name for f in reversed(files)]


def test_sort_falls_back_to_position_then_name(tmp_path):
    files = write_dicom_study(tmp_path, series=1, slices=3, missing_instance_number=True)
    ordered = sort_slices(read_headers(files))
    assert [h.path.name for h in ordered] == [f.name for f in files]  # z = 0, 3, 6
    bare = [
        SliceHeader(p, "s", "se", f"sop{i}", 4, 4, None, None, None, {})
        for i, p in enumerate([Path("b.dcm"), Path("a.dcm")])
    ]
    assert [h.path.name for h in sort_slices(bare)] == ["a.dcm", "b.dcm"]


def test_read_header_skip_reasons(tmp_path):
    (tmp_path / "junk.dcm").write_bytes(b"not a dicom file")
    assert read_header(tmp_path / "junk.dcm") == "not_dicom"
    [f] = write_dicom_study(tmp_path / "s", series=1, slices=1)
    import pydicom

    ds = pydicom.dcmread(f)
    del ds.SeriesInstanceUID
    ds.save_as(tmp_path / "noseries.dcm", enforce_file_format=True)
    assert read_header(tmp_path / "noseries.dcm") == "missing_tag:SeriesInstanceUID"
    ds = pydicom.dcmread(f)
    ds.NumberOfFrames = 2
    ds.save_as(tmp_path / "multi.dcm", enforce_file_format=True)
    assert read_header(tmp_path / "multi.dcm") == "multiframe"


def test_read_header_tolerates_malformed_position_and_orientation(tmp_path):
    import pydicom

    [f] = write_dicom_study(tmp_path, series=1, slices=1, missing_instance_number=True)
    ds = pydicom.dcmread(f)
    ds.ImagePositionPatient = [5.0]  # wrong VM (3 expected): pydicom stores a bare scalar
    ds.ImageOrientationPatient = [1.0, 0.0]  # wrong VM (6 expected): a length-2 MultiValue
    ds.save_as(tmp_path / "badpos.dcm", enforce_file_format=True)
    bad = read_header(tmp_path / "badpos.dcm")
    assert isinstance(bad, SliceHeader)
    assert bad.position is None
    assert bad.orientation is None

    [other] = write_dicom_study(
        tmp_path / "other", series=1, slices=1, missing_instance_number=True
    )
    good = read_header(other)
    assert isinstance(good, SliceHeader)
    ordered = sort_slices([bad, good])
    assert [h.path.name for h in ordered] == sorted([bad.path.name, good.path.name])


def test_require_pydicom_reports_install_hint(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pydicom":
            raise ImportError("no pydicom")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MLverifyError, match="uv sync --extra dicom"):
        dicomio.require_pydicom()


def test_sort_by_position_uses_default_normal_without_orientation():
    def header(name: str, z: float) -> SliceHeader:
        return SliceHeader(Path(name), "s", "se", name, 4, 4, None, (0.0, 0.0, z), None, {})

    ordered = sort_slices([header("b.dcm", 9.0), header("a.dcm", 3.0), header("c.dcm", 6.0)])
    assert [h.path.name for h in ordered] == ["a.dcm", "c.dcm", "b.dcm"]
