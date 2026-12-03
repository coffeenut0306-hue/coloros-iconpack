"""init 的命令行入口。

README 与 AGENTS.md 都写成 `python -m iconpack init mypack`，
而 CLI 早期只认 `--dir`，照文档敲会直接 unrecognized arguments。
这里把三种调用方式都钉住，避免以后改参数时再把文档写空。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iconpack import cli  # noqa: E402


def test_init_positional_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init", "mypack", "--name", "我的图标包"]) == 0
    assert (tmp_path / "mypack" / "iconpack.json").is_file()
    assert (tmp_path / "mypack" / "raw").is_dir()


def test_init_flag_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init", "--dir", "mypack2"]) == 0
    assert (tmp_path / "mypack2" / "iconpack.json").is_file()


def test_init_no_arg_uses_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert (tmp_path / "iconpack.json").is_file()


def test_init_rejects_two_dirs(tmp_path, monkeypatch):
    """位置参数和 --dir 同时给，必须报错。

    静默取一个会造出"建好了但不是我要的目录"这种难查的问题。
    """
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init", "a", "--dir", "b"]) == 1
    assert not (tmp_path / "a").exists()
    assert not (tmp_path / "b").exists()
