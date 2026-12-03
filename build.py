import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent
ASSETS_DIR = PROJECT_ROOT / "assets"
BIN_DIR = PROJECT_ROOT / "bin"
LOCALES_DIR = PROJECT_ROOT / "locales"
LANGUAGES_FILE = PROJECT_ROOT / "languages.json"
DISPLAY_ENABLE_FILE = PROJECT_ROOT / "display_enable.json"
META_FILE = PROJECT_ROOT / "build_meta.py"
ICON_SOURCE = ASSETS_DIR / "icon_source.png"
ICON_FILE = ASSETS_DIR / "app_icon.ico"
DEFAULT_APP_NAME = "YT_Archiver"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="YT_Archiver 타임스탬프 기반 빌드 스크립트"
    )
    parser.add_argument(
        "-c",
        "--clean",
        action="store_true",
        help="빌드 전 PyInstaller 캐시/임시 파일을 정리합니다.",
    )
    parser.add_argument(
        "-n",
        "--name",
        default=DEFAULT_APP_NAME,
        help=f"출력 실행 파일 이름 (기본값: {DEFAULT_APP_NAME})",
    )
    parser.add_argument(
        "-o",
        "--onefile",
        action="store_true",
        help="단일 실행 파일(--onefile)로 빌드합니다.",
    )
    parser.add_argument(
        "-w",
        "--windowed",
        action="store_true",
        help="콘솔 창 없이 GUI 모드(--windowed)로 빌드합니다.",
    )
    return parser.parse_args()


def ensure_ico_file() -> Path | None:
    if ICON_SOURCE.exists():
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        img = Image.open(ICON_SOURCE).convert("RGBA")
        img.save(
            ICON_FILE,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        return ICON_FILE
    if ICON_FILE.exists():
        return ICON_FILE
    return None


def write_build_meta() -> str:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    META_FILE.write_text(
        f'BUILD_TIMESTAMP = "{timestamp}"\n',
        encoding="utf-8",
    )
    return timestamp


def build_exe(args: argparse.Namespace) -> None:
    timestamp = write_build_meta()
    icon_path = ensure_ico_file()
    print(f"[BUILD] 타임스탬프 생성: {timestamp}")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "-y",
        "-n",
        args.name,
        "--add-data",
        f"{META_FILE};.",
    ]

    if args.clean:
        cmd.append("--clean")
        print("[BUILD] --clean 옵션 활성화: 빌드 캐시를 정리합니다.")

    if args.onefile:
        cmd.append("-F")

    if args.windowed:
        cmd.append("-w")

    if icon_path:
        cmd.extend(["-i", str(icon_path)])
        cmd.extend(["--add-data", f"{icon_path};assets"])
        print(f"[BUILD] 아이콘 적용: {icon_path}")
    else:
        print("[WARN] 기본 아이콘 파일이 없습니다. 기본 아이콘으로 빌드됩니다.")

    if BIN_DIR.exists():
        cmd.extend(["--add-data", f"{BIN_DIR};bin"])
    else:
        print("[WARN] bin 폴더가 없습니다. 내장 ffmpeg 없이 빌드됩니다.")

    if LANGUAGES_FILE.exists():
        cmd.extend(["--add-data", f"{LANGUAGES_FILE};."])
        print(f"[BUILD] 언어 목록 포함: {LANGUAGES_FILE.name}")
    else:
        print(f"[WARN] {LANGUAGES_FILE.name} 파일이 없습니다.")

    if DISPLAY_ENABLE_FILE.exists():
        cmd.extend(["--add-data", f"{DISPLAY_ENABLE_FILE};."])
        print(f"[BUILD] 표시 활성화 설정 포함: {DISPLAY_ENABLE_FILE.name}")
    else:
        print(f"[WARN] {DISPLAY_ENABLE_FILE.name} 파일이 없습니다.")

    if LOCALES_DIR.exists():
        cmd.extend(["--add-data", f"{LOCALES_DIR};locales"])
        print(f"[BUILD] 로케일 폴더 포함: {LOCALES_DIR}")
    else:
        print("[WARN] locales 폴더가 없습니다. 다국어 리소스 없이 빌드됩니다.")

    cmd.append(str(PROJECT_ROOT / "main.py"))

    subprocess.run(cmd, check=True, cwd=PROJECT_ROOT)
    print(f"[DONE] 빌드 완료: {PROJECT_ROOT / 'dist' / f'{args.name}.exe'}")


if __name__ == "__main__":
    build_exe(parse_args())
