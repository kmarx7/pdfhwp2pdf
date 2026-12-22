# HWPX 지원 및 전체 버그 수정 보고서 (v0.6.0)

2026-12-22 사용자 요청: "hwpx 파일이 읽히지 않아. hwpx 파일도 적용되게 수정해 주고 전체적인 코드에서 버그 수정해줘." 브랜치 `feat/hwpx-support`.

## 1. 원인

이전 버전은 HWPX를 처음부터 받지 않았다.

- 화면: 파일 선택 `accept`와 확장자 검사가 `.pdf`·`.hwp`만 허용했고 "HWPX는 아직 지원하지 않습니다"를 표시했다.
- 서버: `JobService.create`가 `.hwpx`를 `UNSUPPORTED_FORMAT`(415)으로 거부했다. 확장자를 바꿔도 `FileTypeDetector`가 ZIP 헤더를 "PDF 헤더 확인 불가"로 거부했다.

## 2. 구현 방식

고정 엔진 `hwp-cli 1.3.1`은 HWPX를 직접 읽는다(`로컬 설치 확인`). HWPX에서 만든 JSON IR이 HWP 5 IR과 같은 구조임을 확인했다(`샘플 변환 확인`). 따라서 새 엔진을 만들지 않고 **기존 HWP 경로(분석·DOCX/PDF 변환·후처리·검증·native-embedded)를 그대로 쓴다.**

| 단계 | 변경 |
| --- | --- |
| 형식 판정 | `PK\x03\x04` + `mimetype` 항목 `application/hwp+zip` → `hwpx`. 다른 ZIP(DOCX 등)은 `INVALID_DOCUMENT` |
| 컨테이너 검사 | `app/services/hwpx_container.py`: 항목 수 2,000, 항목 20 MiB·총 200 MiB(실제 압축 해제량으로 측정), 압축률 200배, 경로 조작(`..`·절대 경로) 거부, ZIP 암호화 비트·manifest `encryption-data` → `PASSWORD_PROTECTED`, `Contents/header.xml`·`section*.xml` 필수, Contents XML은 DTD 금지 파서로 형식 확인 |
| 작업 | 입력 `source.hwpx`, 작업 `format: "hwpx"`, 품질 보고서 `source_format: "hwpx"`. 내부 `analysis.format`은 같은 IR 계열이라 `"hwp"` |
| 화면 | `.hwpx` 선택·끌어 놓기 허용, 라벨 "HWPX 한글 문서", HWP → Word / HWP → PDF 버튼이 HWPX에도 동작 |
| 경고 | HWPX 결과에 "한컴오피스 실제 HWPX의 Word 화면 품질은 미검증" 경고 추가 |

`mimetype`이 첫 항목이 아닌 HWPX(Polaris Office 저장본)도 받는다. 엔진 `validate`도 "패키징 규칙 위반" 경고만 내고 유효로 판정한다.

### 엔진 HWPX 읽기의 조용한 손실 차단

고정 엔진은 HWPX 표 테두리 `WAVE`·`DOUBLE_WAVE`·입체선·알 수 없는 이름을 오류 없이 실선(1)으로 읽는다. IR만 보면 손실을 알 수 없으므로 표 셀이 쓰는 `borderFill`을 `header.xml`에서 직접 읽어, 이런 종류가 있으면 `UNSUPPORTED_FEATURE`(`border_line_type_wave` 등)로 중단한다.

## 3. 함께 수정한 버그

| 버그 | 영향 | 수정 |
| --- | --- | --- |
| 표 테두리 파선(2)·일점쇄선(4)·이점쇄선(5)·굵기 다른 이중/삼중선(9~11)·물결선(12·13, HWP 5)을 미지원으로 중단 | 실제 HWPX 48개 중 9개가 파선 하나로 실패 | Word의 같은 선 종류로 매핑. 근사가 필요한 긴 파선(6)·원형 점선(7)·입체선은 계속 거부하고 오류에 요소 이름 표시 |
| HWP → PDF 결과 검사가 업로드용 스캔 판정을 재사용 | 엔진이 만든 빈 쪽·작은 이미지만 있는 쪽 때문에 본문 100%인 결과가 `OCR_REQUIRED`로 실패 | 생성 PDF는 직접 읽고 문자 포함률·이미지 존재만 검사. 빈 쪽은 경고와 `output_blank_page_count`로 표시 |
| 품질 보고서 파일이 없으면 `/quality`가 500 | 내부 오류로 표시 | `RESULT_MISSING`(410) |
| 다운로드 lease 항목이 끝난 뒤에도 남음 | 서버 실행 동안 작업 수만큼 계속 증가 | 0이 되면 제거 |
| 알 수 없는 업로드 형식 오류가 항상 "PDF 파일의 헤더를 확인할 수 없습니다" | HWP·HWPX 사용자에게 잘못된 안내 | "PDF·HWP·HWPX 문서 형식을 확인할 수 없습니다" |
| 하이퍼링크·누름틀 등이 "미지원 문서 요소"로만 표시 | 원인 파악 불가 | `%hlk` 하이퍼링크, `%clk` 누름틀, `%unk` 알 수 없는 필드, `comp` 글자 겹치기 이름 추가 |

## 4. 검증

- 자동 테스트: `.venv/bin/python -m pytest -q` → **211 passed**(이전 185 + 신규 26), 실패·skip 없음. 신규 `tests/test_hwpx.py`(HWP 결과와 본문·표·구역·이미지 동일성, HWPX → PDF, native-embedded, 컨테이너 공격 7종, 압축 해제 제한, mimetype 위치, 테두리 매핑/거부), `tests/test_hwp_pdf.py`(빈 쪽), `tests/test_api.py`(품질 보고서 누락, capabilities).
- 합성 HWPX는 테스트용 HWP를 고정 엔진으로 HWPX로 바꾼 것이다.
- **실문서 구조 확인(로컬, 원본 읽기 전용 복사본):** 이 Mac에 있던 한컴/Polaris 저장 HWPX 48개를 앱 전체 경로로 실행했다. 내용은 출력·기록하지 않았다.
  - Word: 24개 성공(수정 전 0개), 24개는 HWP 5와 같은 기존 미지원 요소로 의도된 중단(묶음 개체, 알 수 없는 필드, 꼬리말·머리말, 누름틀, 하이퍼링크, 표 안 쪽 번호 변경 등).
  - PDF: 22개 성공 + 빈 쪽 버그 수정 후 1개 추가 성공. 1개는 엔진 PDF에서 한글 13자가 실제로 빠져(포함률 98.98%) 부분 결과 금지 정책대로 실패.
- 실서버 HTTP 확인: 별도 포트·별도 작업 폴더로 서버를 띄워 세션 → HWPX 업로드 → 완료 → `sample-table.docx` 다운로드(Word 2007+ 형식)를 확인했다.

## 5. 남은 한계

- 위 "성공"은 구조 검사 통과이며 Word 화면 품질·원본 레이아웃 동일성 확인이 아니다(HWP 직접 변환과 같은 편집용 초안).
- 브라우저 화면 수동 확인은 이번에 하지 못했다(Chrome 확장 미연결). JS 문법 검사와 정적 파일 제공만 확인했다.
- 배포용 HWPX의 정확한 표식은 공개 명세로 확인하지 못했다. manifest 암호화 정보가 있는 경우만 거부하며, 그 밖의 보호 문서는 엔진 오류나 XML 검사로 실패한다.
- 실제 Hancom 암호화 HWPX 샘플로는 검증하지 않았다(합성 manifest로만 확인).

## 6. 다음 단계

1. 성공한 실제 HWPX 결과를 Word에서 열어 한글 화면과 비교(편집·저장 포함).
2. 실문서 실패 상위 요소(묶음 개체 `cont`, 필드 `%unk`, 꼬리말)의 보존 변환 검토.
3. 실제 암호·배포용 HWPX 샘플 확보 후 보호 판정 회귀 추가.
