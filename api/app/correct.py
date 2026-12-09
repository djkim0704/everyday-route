"""2차 거르기 보정표: 사람이 구글 시트('지원금 정리 시트'의 보정 탭)에 정리한 조건을 읽어 judge.py 가 판정할 줄로 바꾼다.

시트를 CSV 로 내려받아 api/app/rules/corrections.csv 에 둔다 (첫 줄은 시트의 칸 이름 그대로, 칸 순서는 상관없음).
'정리함' · '뺌' · '남김' 중 하나에 체크한 줄만 읽고, 서비스ID 가 같은 서비스에만 쓴다. '정리함'을 체크한 줄만 조건을 판정하고, 아니면 1차 결과 그대로 둔다.
체크한 줄끼리 서비스ID 가 겹치면 BadRow 로 멈춘다. 파일이 바뀌면 다음 판정부터 다시 읽는다.
칸 → 판정할 줄:
  받는 사람              나 · 자녀 · 부모님 · 가구, 여러 명은 쉼표로 (비우면 나). 적힌 사람 중 고른 사람마다 판정
  나이 최소 / 최대        꼭 맞아야 하는 줄 (그리고)
  대상 · 가구 · 소득 상한  적힌 것 중 하나라도 맞으면 되는 한 줄 (또는). 대상 · 가구는 쉼표로 여러 개
  그 밖의 조건            조건으로 못 바꾼 글 줄 → 거르지 않고 '그 밖의 조건'으로 보인다
  신청할 곳              지도에 쓰는 곳 이름 (쉼표로 여러 개)
  뺌                    체크하면 결과에서 아예 뺀다 (특정 직업 · 다른 지역 · 사업자 · 끝난 사업 · 시험용 등). '정리함' 없이도 쓴다
  남김                   체크하면 지원유형이 현금 · 융자 · 장학금이 아니어도 살린다 (정부24 유형이 이용권 · 현물 · 기타로 잘못 적힌 현금 지원). '정리함' 없이도 쓴다
모르는 값이 있으면 BadRow 로 멈춘다 (몇 번째 줄 어느 칸인지 알려 줌).
record = {"for": [받는 사람], "lines": [judge 줄], "places": [종류], "memo", "checked": 정리함, "drop": 뺌, "keep": 남김}
"""
import csv
import re
from pathlib import Path

from api.app import places

PATH = Path(__file__).resolve().parent / "rules" / "corrections.csv"

FOR = {"나": "self", "자녀": "child", "부모님": "parent", "가구": "household"}
# 대상 · 가구 칸에 쓰는 이름 → 판정 조건 (judge.check 의 type.value). 이름은 띄어쓰기 · 가운뎃점을 빼고 비교한다
NAMES = {
    "장애인": ("disability", "disabled"), "질병환자": ("health", "patient"), "국가보훈": ("group", "veteran"),
    "임산부": ("pregnancy", "pregnant"), "난임": ("pregnancy", "infertile"), "출산입양": ("pregnancy", "birth"),
    "대학생": ("student", "student"), "근로자": ("job", "worker"), "구직자": ("job", "jobseeker"),
    "농업인": ("group", "farmer"), "어업인": ("group", "farmer"), "축산업인": ("group", "farmer"),
    "임업인": ("group", "farmer"), "북한이탈주민": ("group", "defector"),
    "한부모조손": ("household", "single_parent"), "다자녀": ("household", "many_kids"),
    "1인가구": ("household", "single"), "다문화": ("household", "multicultural"), "무주택": ("housing", "no_house"),
}
CHECKED = {"TRUE", "true", "1", "O", "o", "✓", "v", "V"}

_loaded: tuple[tuple, dict] | None = None


class BadRow(ValueError):
    """보정표에 모르는 값이 있음"""


def _key(name: str) -> str:
    return re.sub(r"[\s·ㆍ]", "", name)


def _split(text: str) -> list[str]:
    return [w.strip() for w in re.split(r"[,，/]", text or "") if w.strip()]


def _number(row: dict, col: str, n: int) -> int | None:
    v = (row.get(col) or "").strip().rstrip("%세")
    if not v:
        return None
    try:
        return int(float(v))
    except ValueError:
        raise BadRow(f"보정표 {n}번째 줄 '{col}' 칸은 숫자여야 해요: {v}") from None


def to_record(row: dict, n: int) -> dict:
    """시트 한 줄 → record. n 은 시트의 줄 번호 (알림용)"""
    who = _split(row.get("받는 사람"))
    for w in who:
        if w not in FOR:
            raise BadRow(f"보정표 {n}번째 줄 '받는 사람'을 모르겠어요: {w} (나 · 자녀 · 부모님 · 가구, 여러 명은 쉼표로)")
    lines = []
    lo, hi = _number(row, "나이 최소", n), _number(row, "나이 최대", n)
    if lo is not None or hi is not None:
        lines.append(_line(f"나이 {lo if lo is not None else ''}~{hi if hi is not None else ''}세", "all",
                           [{"type": "age", "min": lo, "max": hi}]))
    any_of = []
    for col in ("대상", "가구"):
        for name in _split(row.get(col)):
            if _key(name) not in NAMES:
                raise BadRow(f"보정표 {n}번째 줄 '{col}' 칸의 '{name}' 을 모르겠어요 (값 목록 탭의 이름으로)")
            t, v = NAMES[_key(name)]
            any_of.append({"type": t, "value": v})
    income = _number(row, "소득 상한 (중위 %)", n)
    if income is not None:
        any_of.append({"type": "income", "max": income})
    if any_of:
        words = [row.get("대상"), row.get("가구")] + ([f"중위소득 {income}% 이하"] if income is not None else [])
        lines.append(_line(" · ".join(w.strip() for w in words if w and w.strip()), "any", any_of))
    other = (row.get("그 밖의 조건") or "").strip()
    if other:
        lines.append(_line(other, "all", []))
    kinds = {_key(v): k for k, v in places.LABELS.items()}
    found = []
    for name in _split(row.get("신청할 곳")):
        if _key(name) not in kinds:
            raise BadRow(f"보정표 {n}번째 줄 '신청할 곳'의 '{name}' 을 모르겠어요 (값 목록 탭의 이름으로)")
        found.append(kinds[_key(name)])
    return {"for": list(dict.fromkeys(FOR[w] for w in who)) or ["self"], "lines": lines, "places": found, "memo": (row.get("메모") or "").strip(),
            "checked": (row.get("정리함") or "").strip() in CHECKED,
            "drop": (row.get("뺌") or "").strip() in CHECKED, "keep": (row.get("남김") or "").strip() in CHECKED}


def _line(text: str, mode: str, conds: list[dict]) -> dict:
    return {"text": text, "reason": "보정표", "mode": mode, "preferential": False, "open": False, "conds": conds}


def read(path: Path) -> dict[str, dict]:
    """CSV → {서비스ID: record}. '정리함' · '뺌' · '남김' 중 하나에 체크한 줄만"""
    out = {}
    seen = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            sid = (row.get("서비스ID") or "").strip()
            if sid and any((row.get(k) or "").strip() in CHECKED for k in ("정리함", "뺌", "남김")):
                if sid in seen:
                    raise BadRow(f"보정표 {n}번째 줄 '서비스ID'가 {seen[sid]}번째 줄과 겹쳐요: {sid}")
                seen[sid] = n
                out[sid] = to_record(row, n)
    return out


def version() -> float:
    """보정표 파일의 수정 시각 (없으면 0). 판정 작업을 다시 쓸지 정할 때 같이 본다"""
    return PATH.stat().st_mtime if PATH.exists() else 0.0


def all_records() -> dict[str, dict]:
    """보정표 전체 (파일이 바뀌었을 때만 다시 읽음). 파일이 없으면 빈 표"""
    global _loaded
    if not PATH.exists():
        return {}
    stamp = (PATH, PATH.stat().st_mtime)
    if _loaded is None or _loaded[0] != stamp:
        _loaded = (stamp, read(PATH))
    return _loaded[1]
