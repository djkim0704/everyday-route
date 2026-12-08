"""지원금 하나의 상세: 목록 요약 + 공공서비스 원본 글 + 정부24 상세(서류 · 신청 주소 · 문의처 · 법령)"""
from api.app import search, store

def get(*, benefit_id: str) -> dict | None:
    """지원금 하나의 상세. 없으면 None"""
    s = store.by_id.get(benefit_id)
    if not s:
        return None
    return {
        **search.summary(s),
        "purpose": s.get("서비스목적요약"),
        "target": s.get("지원대상"),
        "criteria": s.get("선정기준"),
        "apply_method": s.get("신청방법"),
        "receive_org": s.get("접수기관"),
        "phone": s.get("전화문의"),
        "url": s.get("상세조회URL"),
        **_detail(benefit_id),
    }


EMPTY = {"", "-", "해당없음", "해당 없음", "없음"}


def _split_laws(v: str | None) -> list[str]:
    """'법령A||법령B' → 중복 없는 목록"""
    return list(dict.fromkeys(x.strip() for x in (v or "").split("||") if x.strip()))


def _detail(benefit_id: str) -> dict:
    """정부24 상세에만 있는 칸: 서류 · 온라인 신청 주소 · 문의처 · 근거 법령과 조례"""
    d = {k: (None if (v or "").strip() in EMPTY else v) for k, v in (store.details.get(benefit_id) or {}).items()}
    url = (d.get("apply_url") or "").strip()
    if url and not url.startswith("http"):
        url = "https://" + url
    return {
        "docs": d.get("docs"), "docs_self": d.get("docs_self"), "docs_official": d.get("docs_official"),
        "apply_url": url or None, "contact": d.get("contact"),
        "laws": _split_laws(d.get("laws")), "local_laws": _split_laws(d.get("local_laws")),
    }
