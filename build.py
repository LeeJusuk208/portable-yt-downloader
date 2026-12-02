import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent
ASSETS_DIR = PROJECT_ROOT / "assets"
BIN_DIR = PROJECT_ROOT / "bin"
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
    parser.add_argument(
        "-i",
        "--icon",
        default=None,
        help="빌드에 사용할 .ico 파일 경로 (미지정 시 assets/app_icon.ico 자동 탐색)",
    )
    return parser.parse_args()

def resolve_icon_file(custom_icon: str | None) -> Path | None:
    if custom_icon:
        candidate = Path(custom_icon)
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        if candidate.exists():
            return candidate
        print(f"[WARN] 지정한 아이콘 파일이 없습니다: {candidate}")
        return None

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
        "-y",  # --noconfirm 약어
        "-n",  # --name 약어
        args.name,
        "--add-data",
        f"{META_FILE};.",
    ]

    if args.clean:
        cmd.append("--clean")
        print("[BUILD] --clean 옵션 활성화: 빌드 캐시를 정리합니다.")

    if args.onefile:
        cmd.append("-F")  # --onefile 약어

    if args.windowed:
        cmd.append("-w")  # --windowed 약어

    if icon_path:
        cmd.extend(["-i", str(icon_path)])  # --icon 약어
        cmd.extend(["--add-data", f"{icon_path};assets"])
        print(f"[BUILD] 아이콘 적용: {icon_path}")
    else:
        print("[WARN] 아이콘 파일이 없습니다. 기본 아이콘으로 빌드됩니다.")

    if BIN_DIR.exists():
        cmd.extend(["--add-data", f"{BIN_DIR};bin"])
    else:
        print("[WARN] bin 폴더가 없습니다. 내장 ffmpeg 없이 빌드됩니다.")

    cmd.append(str(PROJECT_ROOT / "main.py"))

    subprocess.run(cmd, check=True, cwd=PROJECT_ROOT)
    print(f"[DONE] 빌드 완료: {PROJECT_ROOT / 'dist' / f'{args.name}.exe'}")


if __name__ == "__main__":
    build_exe(parse_args())