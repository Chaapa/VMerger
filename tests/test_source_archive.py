import hashlib
import zipfile

import pytest

from scripts.verify_source import verify_entries


@pytest.mark.parametrize(
    "names, expected",
    [
        (["VMerger-test/Start.cmd"], None),
        (["VMerger-test/Start.cmd", "VMerger-test/.env"], "Extra"),
        (["VMerger-test/../Start.cmd"], "Invalid"),
        (["VMerger-test/Start.cmd", "Other/README.md"], "Invalid"),
        ([], "Incomplete"),
    ],
)
def test_source_manifest(tmp_path, names, expected):
    archive = tmp_path / "source.zip"
    with zipfile.ZipFile(archive, "w") as out:
        for name in names:
            out.writestr(name, b"start\r\n")
    files = {"Start.cmd": hashlib.sha1(b"blob 6\0start\n", usedforsecurity=False).hexdigest().encode()}
    with zipfile.ZipFile(archive) as source:
        if expected:
            with pytest.raises(ValueError, match=expected):
                verify_entries(source, files)
        else:
            verify_entries(source, files)
            with pytest.raises(ValueError, match="differs"):
                verify_entries(source, {"Start.cmd": b"0" * 40})
