"""客户端保留摘要和失败原因。日志文件不可写时也不影响任务。"""

import pytest

from utils import status


@pytest.fixture
def output(tmp_path, monkeypatch):
    created = []

    def configure(level="", path=tmp_path / "agent.log"):
        sink = status._Output(path, level)
        created.extend(sink.file.handlers)
        monkeypatch.setattr(status, "_output", sink)
        return status.Status(None, "DispatchScan"), path

    yield configure
    for handler in created:
        handler.close()


def test_only_results_and_distinct_warnings_reach_the_client(output, capsys, monkeypatch):
    log, path = output()
    clock = iter((10.0, 10.1, 12.1, 12.2))
    monkeypatch.setattr(status, "monotonic", lambda: next(clock))
    for i in range(100):
        log.note(f"扫描 {i}")
        log.debug("原始识别")
    log.result("已确认 5 支队伍")
    for _ in range(3):
        log.warn("未确认回执")
    log.warn("状态已改变")
    warning = "[WARNING] [DispatchScan] 未确认回执"
    assert capsys.readouterr().out.splitlines() == [
        "已确认 5 支队伍", warning, warning, "[WARNING] [DispatchScan] 状态已改变",
    ]
    text = path.read_text(encoding="utf8")
    assert "扫描 99" in text and "原始识别" not in text and text.count("未确认回执") == 3


@pytest.mark.parametrize("level, expected", [("info", ["INFO"]), (" DEBUG ", ["INFO", "DEBUG"]), ("typo", [])])
def test_verbosity_is_explicit(output, capsys, level, expected):
    log, _ = output(level)
    log.note("步骤")
    log.debug("识别")
    assert [s.split("]")[0][1:] for s in capsys.readouterr().out.splitlines()] == expected


def test_rotation_counts_utf8_bytes_and_keeps_the_two_latest_backups(output, capsys):
    log, path = output()
    handler, = [h for h in status._output.file.handlers if isinstance(h, status._AgentFile)]
    assert (handler.maxBytes, handler.backupCount) == (4 * 1024 * 1024, 2)
    handler.maxBytes = 512
    for i in range(6):
        log.note(f"记录 {i} " + "测" * 96)
    files = sorted(path.parent.glob("agent.log*"))
    assert [f.name for f in files] == ["agent.log", "agent.log.1", "agent.log.2"]
    for index, file in enumerate(files):
        assert file.stat().st_size <= handler.maxBytes
        assert f"记录 {5 - index} " in file.read_text(encoding="utf8")
    assert capsys.readouterr().out == ""


def test_unwritable_log_never_hides_errors(output, tmp_path, capsys):
    root = tmp_path / "unwritable"
    root.touch()
    log, _ = output(path=root / "agent.log")
    log.warn("停止操作")
    out = capsys.readouterr()
    assert "停止操作" in out.out and not out.err
