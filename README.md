# YT Archiver

Windows 환경에서 간편하게 사용할 수 있는 개인용 포터블 YouTube 아카이빙 도구입니다.  
별도의 외부 환경 설정 없이 YouTube 영상을 **MP4(영상)** 또는 **MP3(음성)** 포맷으로 추출하여 로컬에 보관할 수 있습니다.

---

## 주요 기능

* **간편한 GUI:** `customtkinter` 기반의 깔끔하고 직관적인 인터페이스
* **포맷 선택 지원:** MP4(영상) 및 MP3(음성) 변환 다운로드 지원
* **실시간 상태 확인:** 다운로드 대상 영상의 썸네일 미리보기 및 진행 로그 출력
* **완전 포터블 빌드:** `ffmpeg` 바이너리를 내부에 패키징하여 단일 실행 파일(`.exe`)로 배포 및 실행 가능
* **자동화된 빌드 관리:** 멀티사이즈 `.ico` 아이콘 자동 생성 및 타임스탬프 기반 빌드 메타데이터 관리

---

## 프로젝트 구조

```text
yt-archiver/
├── assets/                 # 앱 아이콘 소스(icon_source.png) 및 생성된 .ico 파일
├── bin/                    # 패키징에 포함될 ffmpeg 바이너리 (ffmpeg.exe, ffprobe.exe)
├── build.py                # PyInstaller 기반 빌드 및 아이콘 생성 자동화 스크립트
├── downloader.py           # yt-dlp 기반 미디어 다운로드 핵심 로직
├── download_util.py        # 경로 해석(개발/빌드 환경 분기) 및 유틸리티 함수
├── main.py                 # customtkinter 기반 메인 UI 및 이벤트 핸들링
└── requirements.txt        # Python 의존성 패키지 목록
```

---

## 시작하기 (개발 환경)

### 1. 사전 준비
* Python 3.10 이상
* `bin/` 디렉터리 내에 `ffmpeg.exe` 및 `ffprobe.exe` 배치

### 2. 의존성 설치
```bash
pip install -r requirements.txt
```
*(주요 패키지: `customtkinter`, `yt-dlp`, `Pillow`, `pyinstaller`)*

### 3. 프로그램 실행
```bash
python main.py
```

---

## 실행 파일(.exe) 빌드

`build.py` 스크립트를 통해 아이콘 생성과 빌드 메타데이터 갱신을 포함한 패키징을 진행할 수 있습니다.

### 빌드 옵션

| 약어 | 풀네임 | 설명 | 기본값 |
| :--- | :--- | :--- | :--- |
| `-c` | `--clean` | 빌드 전 PyInstaller 캐시 및 임시 파일 정리 | `False` |
| `-i` | `--icon` | 사용할 `.ico` 파일 경로 지정 | `assets/app_icon.ico` 자동 탐색 |
| `-n` | `--name` | 출력 `.exe` 파일 이름 | `YT_Archiver` |
| `-o` | `--onefile` | 단일 실행 파일(`.exe`)로 빌드 | `False` |
| `-w` | `--windowed` | 콘솔 창 없이 GUI 모드로 빌드 | `False` |

### 실행 예시

```bash
# 일반 단일 파일 GUI 빌드
python build.py -o -w

# 캐시 정리 및 아이콘 지정 후 빌드
python build.py -c -o -w -i assets/app_icon.ico
```

빌드가 완료되면 `dist/` 폴더 내에 실행 파일이 생성됩니다.

---

## 참고 사항
* 본 도구는 개인적인 학습 및 소장 목적의 미디어 아카이빙을 위해 제작되었습니다. 저작권 및 플랫폼 이용약관을 준수하여 사용해 주세요.
