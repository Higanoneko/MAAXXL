"""源码不提交画布布局。检查清理前后的 JSON、顺序、手写注释和换行符。"""

import pytest

from tools.clean_mpe import changes, clean


def test_resource_sources_are_clean():
    assert not changes(), "请先备份需要的画布，再运行 tools/clean_mpe.py --write"


@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_preserve_comments_and_literals(nl):
    source = """{
    "$__mpe_config_sample": {
        "$__mpe_code": {"zoom": 1.2}
    },
    // 手写注释
    "A": {
        "desc": "$__mpe_literal",
        "next": ["B"],
        "$__mpe_code": {"position": {"x": 1}}
    },
    "B": {}
}
"""
    expected = """{
    // 手写注释
    "A": {
        "desc": "$__mpe_literal",
        "next": ["B"]
    },
    "B": {}
}
""".replace("\n", nl)
    assert clean(source.replace("\n", nl)) == clean(expected) == expected


def test_unrecognized_inline_metadata_is_not_reformatted():
    with pytest.raises(ValueError):
        clean('{"A": {"$__mpe_code": 1}}')
