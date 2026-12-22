from collections import Counter

import pymupdf

from app.domain.errors import DomainError
from app.quality.validator import normalized


def read_generated_pdf(path, max_pages):
    """엔진이 만든 PDF의 쪽별 본문. 업로드용 DocumentAnalyzer의 스캔(OCR) 휴리스틱은 쓰지 않는다.

    엔진이 빈 쪽이나 작은 이미지만 있는 쪽을 만들면 스캔 PDF로 오인해 OCR_REQUIRED로
    실패하던 문제를 막는다. 본문 누락은 아래 문자 포함률 검사가 따로 거부한다.
    """
    try:
        with pymupdf.open(path) as pdf:
            if pdf.needs_pass or pdf.is_encrypted or pdf.is_repaired or pdf.page_count == 0:
                raise DomainError("VALIDATION_FAILED", "생성한 PDF의 구조를 확인하지 못했습니다.")
            if pdf.page_count > max_pages:
                raise DomainError("PAGE_LIMIT_EXCEEDED", f"PDF는 {max_pages}쪽까지 변환할 수 있습니다.")
            texts = [page.get_text("text") for page in pdf]
            images = sum(len(page.get_image_info()) for page in pdf)
            return texts, images
    except DomainError:
        raise
    except Exception as error:
        raise DomainError("VALIDATION_FAILED", "생성한 PDF를 다시 열지 못했습니다.") from error


class PdfQualityValidator:
    def validate(self, path, original, max_pages):
        texts, images = read_generated_pdf(path, max_pages)
        expected = Counter(normalized("".join(original.page_texts)))
        actual = Counter(normalized("".join(texts)))
        coverage = sum((expected & actual).values()) / max(1, sum(expected.values()))
        if not expected or coverage < 0.99:
            raise DomainError("VALIDATION_FAILED", "생성한 PDF에서 원본 HWP 본문을 충분히 확인하지 못했습니다.",
                              details={"character_coverage": round(coverage, 5)},
                              suggestion="본문이 누락된 부분 결과는 제공하지 않습니다. 한글 뷰어의 PDF 인쇄를 사용해 주세요.")
        if original.engine_data.get("image_hashes") and not images:
            raise DomainError("VALIDATION_FAILED", "생성한 PDF에서 원본의 이미지를 확인하지 못했습니다.")
        blank = [number for number, text in enumerate(texts, start=1) if not "".join(text.split())]
        if blank:
            listed = ", ".join(map(str, blank[:10])) + (" 등" if len(blank) > 10 else "")
            original.warnings.append(f"PDF 결과에 글자가 없는 쪽이 {len(blank)}개 있습니다({listed}쪽). 엔진의 쪽 나눔이 원본과 다를 수 있으니 확인해 주세요.")
        return {"schema_version": "1.0", "validation_status": "structural_pass",
                "route": "hwp_cli_to_pdf", "output_format": "pdf", "quality_scope": "text_and_image_presence_checks_only",
                "metrics": {"character_coverage": {"status": "measured", "value": round(coverage, 5),
                                                   "method": "normalized_character_multiset", "reading_order_verified": False},
                            "source_page_count": {"status": "not_measured", "value": None},
                            "output_page_count": {"status": "measured", "value": len(texts)},
                            "output_blank_page_count": {"status": "measured", "value": len(blank)},
                            "output_image_count": {"status": "measured", "value": images},
                            "visual_ssim": {"status": "not_measured", "value": None}},
                "warnings": original.warnings, "manual_review": {"visual_review": "not_performed"}}
