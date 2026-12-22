# 프로젝트 개발 지침

## 목적과 현재 단계

PDF·HWP·HWPX를 실제로 편집 가능한 DOCX로 변환한다. 본문 페이지 전체를 이미지로 삽입하는 방식과 숨은 텍스트로 편집 가능성을 가장하는 방식은 금지한다. PDF MVP와 사용자 후속 요청에 따른 HWP 5 → DOCX 베타, HWP 5 → PDF 베타(v0.5.0), HWPX 입력(v0.6.0)을 구현했다. 실제 Word 편집·실문서 품질 관문은 미완료다. 현재 구현 상태는 [README.md](README.md), [docs/PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md), [docs/HWP_PDF_REPORT.md](docs/HWP_PDF_REPORT.md)를 우선 확인한다. 이전 단계는 [docs/STAGE2_REPORT.md](docs/STAGE2_REPORT.md), [docs/HWP_REPORT.md](docs/HWP_REPORT.md)를 참고한다. HWPX는 [docs/HWPX_REPORT.md](docs/HWPX_REPORT.md)를 따른다. 같은 hwp-cli IR로 HWP 경로를 재사용하고 `services/hwpx_container.py`가 컨테이너를 먼저 검사한다. 고정 엔진은 HWPX 테두리 WAVE·입체선을 실선으로 읽으므로 `unread_border_types` 검사를 제거하지 않는다.

## Git 작업 방식

- 사용자 지정 원격 저장소는 `https://github.com/kmarx7/pdfhwp2pdf.git`이다.
- 사용자는 구현·테스트 후 커밋·푸시를 요청했다. 기능이 달라지는 작업은 별도 브랜치에서 진행한다. PDF는 `feat/pdf-docx-mvp`, HWP 추가는 `feat/hwp-docx`다.
- HWP 쪽 번호 추가는 `feat/hwp-page-numbers`다. `services/hwp_page_numbers.py`의 제한된 pgnp 해석과 후처리·필드 검증을 함께 유지한다. 본문 중간 설정을 구역 전체 설정으로 조용히 바꾸지 않는다.
- 이후 원본 파일명 유지는 `feat/preserve-download-filenames`, 업로드·변환 버튼 배치와 다음 파일 선택은 `feat/upload-convert-actions`다. 이 기능 브랜치들은 2026-11-20 PR #1로 `main`에 병합했다(병합 커밋 `688a955`). 이후 작업은 `main`에서 새 브랜치를 만들어 진행한다. 공개 배포는 하지 않았다.
- 원격 변경을 먼저 확인하며 강제 푸시·사용자 커밋 덮어쓰기를 하지 않는다. `.venv`, runtime, 사용자 문서·비밀 정보는 커밋하지 않는다.

## 작업 전 확인

- 최신 전체 맥락은 [docs/PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md)를 우선 확인한다. 단계별 보고서에는 당시의 고정 파일명·CLI만 제공 등 현재와 달라진 이력이 있으므로 README와 최신 기록을 함께 따른다.

- [README.md](README.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/CONVERSION_SPEC.md](docs/CONVERSION_SPEC.md), [docs/TEST_PLAN.md](docs/TEST_PLAN.md)를 읽는다.
- 문서의 `계획`, `공식 문서 확인`, `로컬 설치 확인`, `샘플 변환 확인`, `실문서 품질 확인`을 구분한다. 설계 트리를 이미 존재하는 코드로 설명하지 않는다.
- 클래스·함수·파일명은 영어, 사용자 UI·설계 문서는 한국어로 작성한다.

## 환경과 의존성

- 프로젝트 `.venv`의 Python 3.11을 사용한다. 시스템 Python, 전역 pip, 다른 프로젝트 환경을 변경하지 않는다. sudo·전역 설치·자동 Homebrew 설치를 하지 않는다.
- 패키지 설치 성공을 import/버전 확인 및 최소 smoke로 검증한다. 설치 기준은 `requirements.lock`(검증 환경 전체 고정)이며 `requirements-probe.txt`는 조사용 후보다. `pyproject.toml`에는 직접 import하는 패키지를 모두 선언한다. 의존성 변경 시 세 파일과 lock 머리말의 검증 환경·테스트 결과를 함께 갱신하고 플랫폼별 차이를 기록한다.
- `package.json`은 Python 서버 실행·테스트용 스크립트만 둔다. npm 의존성·프런트엔드 빌드를 추가하지 않는다. 버전은 `app/config.py`의 `APP_VERSION` 한 곳에서 관리하고 `pyproject.toml`·`package.json`과 일치시킨다(`tests/test_version.py`).
- 클라우드 서비스, 유료 API, 데이터베이스, 새 외부 인프라는 사용자 승인 없이 추가하지 않는다. 로컬 엔진도 패키지·시스템 앱 설치 범위와 자원 비용을 명확히 한다.
- PyMuPDF·pyhwp·ONLYOFFICE 등 라이선스를 각 버전/의존성별로 기록한다. `pdf2docx`의 MIT를 전이 의존성 전체 라이선스로 취급하지 않는다.
- HWP 엔진은 `hwp-cli 1.3.1` macOS arm64 배포물을 `.tools/`에 고정 설치한다. 실행 파일 무결성 검사를 유지하고 전역 설치·자동 업데이트를 하지 않는다. 고정 버전의 `--strict`는 DOCX 손실을 검사하지 않으므로 자체 미지원 요소·표·이미지 검증을 제거하지 않는다.

## 엔진 구현

- `ConversionEngine` 계약과 등록부를 통해 엔진을 교체한다. HWP/HWPX의 파일 읽기·텍스트 추출을 DOCX 서식 변환 완료로 취급하지 않는다.
- 구현되지 않은 엔진은 등록하지 않거나 `unavailable`로 반환한다. 가짜 변환 함수·빈 DOCX·다른 확장자 이름 변경으로 성공을 만들지 않는다.
- 엔진/모드 지원은 환경 probe + 계약 테스트 + 실문서 관문으로 활성화한다. OCR을 조용히 생략하거나 일부 페이지를 버리지 않는다.
- 외부 실행은 인자 배열·`shell=False`·timeout·전용 작업 경로를 사용한다. 변환은 요청 처리 이벤트 루프와 분리된 자식 프로세스에서 실행한다.
- 후처리로 원본 문단·run을 통째로 덮어써 스타일을 잃지 않는다. XML 조작은 전용 모듈에 격리하고 재열기·렌더링 회귀 검증을 추가한다.

## 파일·작업·오류

- 사용자 요청으로 다운로드 이름은 원본 basename을 이어받는다. `services/filenames.py`에서 정리한 표시 이름만 작업 수명 동안 메타데이터에 저장하고 API·UTF-8 다운로드 헤더·Blob 다운로드·화면 안내를 일치시킨다. 서버 파일 경로에는 사용하지 않고 원본 경로/파일명을 로그에 남기지 않는다. 삭제·만료 시 표시 이름도 제거하고 이전 이름 없는 작업은 `converted.*`로 대체한다.

- 2026-12-22 사용자 결정: 설정 패널을 없앤 한 열 흐름이다. 변환 성공 시 macOS에서는 `services/desktop.save_to_downloads`로 결과를 `~/Downloads`에 자동 저장하고 파일 열기·폴더에서 보기를 제공한다. 기존 파일은 `xb`로 절대 덮어쓰지 않고 `이름 (n)`을 쓴다. 저장 경로는 작업 메타에만 두고 API에는 이름만 낸다. 열기 전 위치·해시를 다시 확인한다.
- 2026-12-22 사용자 결정: HWP·HWPX 초안 DOCX의 원본 글꼴 이름을 바꾸지 않는다. 이 Mac에 없는 글꼴(휴먼명조·HY 계열 등)을 함초롬 등으로 바꾸거나 다른 이름으로 포함하지 않는다. 받는 쪽 Windows에서 원본 글꼴로 보이는 것을 우선한다. 조사 내용·대안 순서는 `docs/PROJECT_HISTORY.md`의 같은 날짜 글꼴 절을 따른다.
- 사용자가 가진 원본 파일을 읽기 전용으로 취급한다. 삭제는 앱 작업 루트의 업로드 복사본·산출물에만 적용한다. 경로를 resolve한 뒤 루트 밖 파일과 심볼릭 링크를 거부한다.
- 파일 수명·크기·ZIP/XML 상한·타임아웃은 ARCHITECTURE를 따른다. 실패·취소·재시작·다운로드 중 삭제까지 검증한다.
- 문서의 매크로, 스크립트, 외부 링크 리소스를 실행·자동 조회하지 않는다. 본문·파일명·문서 절대 경로는 로그에 남기지 않는다.
- 오류 코드와 한국어 원인/다음 조치를 반환한다. 실패를 HTTP 200 성공이나 `succeeded`로 숨기지 않는다. 엔진 세부 진행률이 없으면 비율은 `null`이다.

## 검증과 인계

- 2026-10-27 v0.5.0 최신 추가는 `docs/HWP_PDF_REPORT.md`다. `feat/desktop-launcher`의 macOS 아이콘 실행기를 포함한 `feat/hwp-pdf-conversion`에서 HWP → PDF 버튼을 제공한다. 한글 뷰어의 PDF 인쇄와 다른 `hwp-cli` 렌더러이며 native 기준 PDF를 자동 대체/등록하지 않는다. PDF 결과의 MIME·파일명·재시작 복구·수명 정책을 DOCX와 함께 유지하고 `output_format`이 없는 이전 작업은 DOCX로 취급한다.

- 최신 상태는 `docs/NATIVE_WEB_REPORT.md`다. `feat/native-web-conversion` v0.4.0에서 HWP UI 기본을 `native_embedded`로 연결했다. 기준 PDF는 HWP SHA-256별 등록본 또는 사용자 첨부본이며 수동 한글 PDF 출력은 여전히 필요하다. 현재 사용자 문서는 등록본을 사용한다. 2026-11-20 사용자 결정: HWP를 새로 올렸을 때 등록된 기준 PDF가 없으면 버튼을 막지 않고 편집용 초안(`balanced`)을 **화면에 이유를 표시한 채** 선택한다(`autoDraft`). 사용자가 직접 글꼴 포함 방식을 고르면 초안으로 다시 바꾸지 않고 기준 PDF를 요구한다. 기준 PDF를 추가하면 글꼴 포함 방식으로 돌아간다. 변환 시작 후 본문 불충분·글꼴 미발견·native 실패는 여전히 초안으로 자동 전환하지 않는다. 아래 CLI만 제공한다는 기록은 이전 단계 이력이다.

- `docs/HWP_LAYOUT_REVIEW.md`의 실제 Word 검토를 우선한다. 사용자 원본 16쪽 대비 기존 DOCX 8쪽으로 품질 미달이 확인됐다. `fix/hwp-layout-fidelity`는 레이아웃 힌트의 부분 복원이며 원본 레이아웃 보존 완료가 아니다. UI에서 HWP를 편집용 초안으로 설명한다. 구조 테스트 85개 통과를 시각 품질 합격으로 보고하지 않는다.
- 후속 사용자 평가는 `native-embedded` 후보가 원본과 비슷하게 잘 나왔다는 것이다. 후속 개선은 이 한글 뷰어 PDF 경유 + 글꼴 포함 후보를 기준으로 우선한다. 현재 Word 18쪽/원본 16쪽, 약 52MB이며 앱의 자동 HWP 경로에는 아직 연결되지 않았다. 사용자의 긍정 평가를 전체 후보 일괄 실패라는 이전 판단으로 덮어쓰지 않는다.
- 2026-10-25 단계 마무리 상태는 `docs/HANDOFF.md`를 우선 확인한다. `feat/native-pdf-docx-workflow`에서 선호 경로를 `scripts/convert_reference_pdf.py`와 로컬 글꼴 포함 모듈로 정식화했다. 전체 97개 테스트 통과, 실제 기준 후보와 본문 XML·글꼴 연결 데이터 동일함을 확인했다. PDF 출력은 수동, 후속 처리는 CLI이며 웹앱 자동 HWP 경로는 아니다. 글꼴 플래그 거부와 기존 출력/원본 보존을 유지한다.

- 2026-12-22 최신 결과는 211 passed다(v0.6.0 HWPX, 이전 2026-11-23은 185 passed, 6 warnings).
- HWP 칸 높이를 Word 최소 행 높이로 그대로 쓰면 내용을 지워도 칸이 줄지 않아 편집할 수 없다. 빈 공간이 큰 행은 `hwp_layout.blank_space`가 최소 높이 대신 삭제 가능한 빈 줄(공간의 70%)로 바꾸고, 원본에서 새 쪽이던 다음 표에 쪽 나누기를 둔다. 70%를 100%로 올리면 Word에서 쪽이 넘친다(12 → 15쪽).
- HWP 내어쓰기(음수 indent)는 첫 줄을 왼쪽 여백에 두고 둘째 줄부터 들인다. Word `hanging`만 쓰면 첫 줄이 표 칸 왼쪽 밖으로 나가 잘리므로 `left`에 내어쓰기 폭을 더한다(`hwp_layout.indentation`).
- HWP 셀은 LIST_HEADER `0x10000`(안 여백 지정)일 때만 자기 여백을 쓰고, 아니면 표의 `inner_margins`를 쓴다(`effective_cell_margins`). 셀 여백 0을 그대로 쓰면 글자가 칸 테두리에 붙는다.
- HWP 퍼센트 줄 간격은 글자 크기 기준이다(12pt × 160% = 19.2pt). Word `auto` 배수로 옮기면 글꼴 줄 높이(맑은 고딕 1.33배)가 다시 곱해져 줄이 약 33% 커진다. `hwp_layout`은 문단의 가장 큰 글자 크기로 pt 고정 높이를 계산하고, 그림이 든 문단만 `atLeast`로 둔다. 작업 실행 중 50ms마다 도는 감시 코드는 worker가 파일을 지우거나 옮기는 경합을 견뎌야 한다. `directory_bytes`의 `FileNotFoundError`가 정상 HWP 작업을 `INTERNAL_ERROR`로 실패시킨 간헐 오류를 수정했으며 `tests/test_workspace_race.py`로 회귀를 막는다.
- 기능 구현 후 `.venv/bin/python -m pytest`로 변경 범위에 맞는 테스트를 실행한다. 설치·실행 불가라면 명령·원인·미실행 범위를 기록한다. skip은 pass가 아니다.
- 실제 샘플이 없으면 품질을 검증했다고 쓰지 않는다. 합성 smoke, OOXML 구조 검사, Word 수동 편집, 시각 비교를 별도로 기록한다.
- 기능·API·지원 범위 변경과 함께 명세를 갱신한다. 완료 보고에 변경 내용, 검증 명령·결과, 남은 한계, 다음 단계 명세를 남긴다.
- 단계 1 이후 서버를 시작할 때는 우선 `127.0.0.1`·단일 API worker를 유지한다. 공개 배포는 별도 범위다.
