# YT_Archiver

YouTube 단일 영상 및 재생목록을 **MP3(오디오)** 또는 **MP4(비디오)** 형식으로 간편하게 다운로드할 수 있는 Windows 데스크톱 애플리케이션입니다.

---

## 주요 기능

* **단일 영상 및 재생목록 지원:** URL 입력 또는 붙여넣기(`Ctrl+V`) 시 썸네일, 영상 제목, 재생목록 항목 목록을 자동으로 미리봅니다.
* **포맷 및 품질 선택:**
  * **MP3:** 고음질(320kbps) / 중간(192kbps) / 저음질(128kbps)
  * **MP4:** 고화질(최대 원본 해상도) / 중간(720p 이하) / 저화질(480p 이하)
* **네이티브 감각의 커스텀 타이틀바 (`PySide6`):** Windows 창 스냅, 테두리 리사이즈, 부드러운 최소화/최대화 전환을 지원하며 상단 바에서 언어를 즉시 전환할 수 있습니다.
* **다국어 및 동적 툴팁 지원:** `languages.json`, `display_enable.json`, `locales/*.json`을 통해 UI 문구와 툴팁 표시 여부를 관리합니다.

---

## 프로젝트 구조

```text
YT_Archiver/
├── main.py                # PySide6 기반 메인 UI 및 커스텀 타이틀바
├── downloader.py          # 미디어 다운로드 및 화질/음질 정책 관리
├── download_util.py       # yt-dlp 실행 및 진행률 훅 유틸리티
├── locale_manager.py      # 다국어(JSON) 및 툴팁 제어 매니저
├── build.py               # PyInstaller 기반 Windows 실행 파일 빌드 스크립트
├── requirements.txt       # Python 의존성 목록
├── languages.json         # 지원 언어 목록 및 기본 언어 설정
├── display_enable.json    # UI 요소/툴팁 활성화 설정
├── locales/               # 언어별 메시지 리소스 폴더
├── assets/                # 앱 아이콘 (icon_source.png / app_icon.ico)
└── bin/                   # 내장 ffmpeg 실행 파일 폴더 (선택 사항)
```

---

## 설치 및 실행 방법

### 1. 환경 준비
Python 3.10 이상 환경을 권장합니다.

```bash
pip install -r requirements.txt
```

> **참고:** MP3 변환 및 고화질 MP4 영상·음성 병합을 위해 `ffmpeg`가 필요합니다. 시스템 PATH에 `ffmpeg`를 등록하거나 프로젝트 루트의 `bin/` 폴더 안에 `ffmpeg.exe`, `ffprobe.exe`를 배치해 주세요.

### 2. 프로그램 실행

```bash
python main.py
```

---

## Windows 실행 파일(.exe) 빌드

`build.py`를 사용하면 빌드 타임스탬프(`build_meta.py`)와 아이콘(`assets/app_icon.ico`), 로케일 및 `bin/` 리소스를 포함하여 패키징할 수 있습니다.

```bash
# 콘솔 창 없는 단일 실행 파일로 빌드
python build.py -w -o -c
```

* `-w`, `--windowed`: 콘솔 창 없이 GUI 모드로 빌드
* `-o`, `--onefile`: 단일 `.exe` 파일로 패키징
* `-c`, `--clean`: 빌드 전 PyInstaller 캐시 정리
* `-n`, `--name`: 출력 실행 파일 이름 지정 (기본값: `YT_Archiver`)
