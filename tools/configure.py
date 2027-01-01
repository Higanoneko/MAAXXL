import json
from pathlib import Path
import shutil

assets_dir = Path(__file__).parent.parent.resolve() / "assets"


def _without_editor_fields(value):
    if isinstance(value, dict):
        return {k: _without_editor_fields(v) for k, v in value.items() if not k.startswith("$__mpe_")}
    if isinstance(value, list):
        return [_without_editor_fields(item) for item in value]
    return value


def copy_release_resources(source: Path, target: Path) -> None:
    """两种分发包共用同一资源范围。剔除编辑器本机路径与画布，不改开发目录。"""
    import jsonc

    for path in source.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix not in (".json", ".jsonc", ".png", ".csv", ".onnx") and path.name not in ("keys.txt", "README.md"):
            continue
        dest = target / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in (".json", ".jsonc"):
            data = jsonc.loads(path.read_text(encoding="utf-8-sig"))
            payload = json.dumps(_without_editor_fields(data), ensure_ascii=False, separators=(",", ":"))
            dest.write_text(payload + "\n", encoding="utf-8", newline="\n")
        elif path.name in ("keys.txt", "README.md"):
            # 同一份 OCR 子模块在 Git for Windows 可能检出为 CRLF。只规范分发副本。
            dest.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        else:
            if path.suffix == ".png":
                with path.open("rb") as image:
                    if image.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise ValueError(f"无效 PNG 文件 {path.name}")
            shutil.copyfile(path, dest)


# MaaCommonAssets 的韩语识别模型没有单独的检测器。沿用其说明推荐的中文 v4 检测器。
DEFAULT = Path("ppocr_v6/small")
KOREAN = Path("ppocr_v3/ko_kr")
OCR_SOURCES = {
    **{Path(name): DEFAULT / name for name in ("det.onnx", "rec.onnx", "keys.txt")},
    Path("ko_kr/det.onnx"): Path("ppocr_v4/zh_cn/det.onnx"),
    Path("ko_kr/rec.onnx"): KOREAN / "rec.onnx",
    Path("ko_kr/keys.txt"): KOREAN / "keys.txt",
}


def configure_ocr_model(root: Path = assets_dir):
    """保留已安装模型，补齐全新安装或从只有默认模型的版本升级所缺的文件。"""
    dest = root / "resource/base/model/ocr"
    source = root / "MaaCommonAssets/OCR"
    pending = [(source / origin, dest / name) for name, origin in OCR_SOURCES.items()
               if not (dest / name).is_file() or not (dest / name).stat().st_size]
    missing = [str(p) for p, _ in pending if not p.is_file() or not p.stat().st_size]
    if missing:
        raise SystemExit("OCR 文件缺失，请先执行 git submodule update --init assets/MaaCommonAssets\n"
                         + "\n".join(missing))
    for origin, target in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, target)
    for model, folder in ((DEFAULT, dest), (KOREAN, dest / "ko_kr")):
        note = source / model / "README.md"
        if note.is_file() and not (folder / "README.md").exists():
            shutil.copy2(note, folder)


if __name__ == "__main__":
    configure_ocr_model()

    print("OCR model configured.")
