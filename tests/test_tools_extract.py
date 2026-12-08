"""下载回来的压缩包不能无条件解压。

官方源也可能被劫持/镜像同步出错；`../../` 这类条目会把文件写到目标目录之外。
"""

from __future__ import annotations

import io
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iconpack import tools  # noqa: E402


def test_zip_traversal_is_rejected(tmp_path):
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("ok.txt", "fine")
        z.writestr("../../escaped.txt", "nope")
    with pytest.raises(RuntimeError) as e:
        tools._extract_zip(zpath, tmp_path / "out")
    assert "越界" in str(e.value)
    assert not (tmp_path / "escaped.txt").exists()


def test_zip_normal_file_extracts(tmp_path):
    zpath = tmp_path / "good.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("dir/a.txt", "hello")
    out = tmp_path / "out"
    tools._extract_zip(zpath, out)
    assert (out / "dir" / "a.txt").read_text() == "hello"


def test_tar_traversal_is_rejected(tmp_path):
    tpath = tmp_path / "evil.tar.gz"
    data = b"x"
    with tarfile.open(tpath, "w:gz") as tf:
        info = tarfile.TarInfo("../../escaped2.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(RuntimeError):
        tools._extract_any(tpath, tmp_path / "out2")
    assert not (tmp_path / "escaped2.txt").exists()
