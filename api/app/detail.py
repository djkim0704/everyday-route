"""지원금 하나의 상세: 목록 요약 + 공공서비스 원본 글 + 정부24 상세(서류 · 신청 주소 · 문의처 · 법령)"""
from api.app import search


def get(s: dict, raw: dict) -> dict:
    """지원금 하나의 상세. s = 서비스(serviceList 원본), raw = 정부24 상세 원본(serviceDetail, 없으면 {})"""
    return {
        **search.summary(s),
        "purpose": s.get("서비스목적요약"),
        "target": s.get("지원대상"),
        "criteria": s.get("선정기준"),
        "apply_method": s.get("신청방법"),
        "receive_org": s.get("접수기관"),
        "phone": s.get("전화문의"),
        "url": s.get("상세조회URL"),
        **_detail(raw),
    }


EMPTY = {"", "-", "해당없음", "해당 없음", "없음"}


def _split_laws(v: str | None) -> list[str]:
    """'법령A||법령B' → 중복 없는 목록"""
    return list(dict.fromkeys(x.strip() for x in (v or "").split("||") if x.strip()))


def _detail(raw: dict) -> dict:
    """정부24 상세에만 있는 칸: 서류 · 온라인 신청 주소 · 문의처 · 근거 법령과 조례"""
    d = {k: (None if not isinstance(v, str) or v.strip() in EMPTY else v.strip()) for k, v in raw.items()}
    url = d.get("온라인신청사이트URL") or ""
    if url and not url.startswith("http"):
        url = "https://" + url
    return {
        "docs": d.get("구비서류"), "docs_self": d.get("본인확인필요구비서류"), "docs_official": d.get("공무원확인구비서류"),
        "apply_url": url or None, "contact": d.get("문의처"),
        "laws": _split_laws(d.get("법령")), "local_laws": _split_laws(d.get("자치법규")),
    }
