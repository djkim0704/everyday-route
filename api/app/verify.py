"""LLM 이 뽑은 조건을 코드로 한 번 더 검토한다. 판정은 바꾸지 않고, 어긋난 점(issues)을 남겨 뽑기 기준(extract.json)을 고치는 데 쓴다.

검토하는 것 (issue 의 kind):
  근거 없음    줄의 text(원문 근거 구절)가 서비스 글에 그대로 없다 → 지어냈거나 바꿔 썼다
  숫자 다름    나이 · 소득 · 거주 기간 숫자가 근거 구절의 숫자와 다르다 ('미만'은 하나 빼고 '초과'는 하나 더한 것도 맞음)
  코드와 다름  정부24 지원조건 코드(나이 JA0110~0111 · 소득 JA0201~0205 · 대상 JA03xx · JA04xx)가 제한하는데
              뽑은 조건에 없거나 범위가 다르다
  버린 값      ai.normalize 가 extract.json 에 없어서 버린 종류 · 값
  못 바꾼 줄   필수 줄인데 조건으로 못 바꿨다 (판정에서 '그 밖의 조건')
issue = {"kind", "line"(줄 번호 | None), "msg"}
"""
import re

from api.app import judge

INCOME_BANDS = {"JA0201": (0, 50), "JA0202": (51, 75), "JA0203": (76, 100), "JA0204": (101, 200), "JA0205": (201, None)}
TARGET_NONE, HOUSE_NONE = "JA0322", "JA0410"
# 정부24 대상 코드 → 뽑은 조건(type.value). 한 코드에 여러 조건이 맞을 수 있다
CODE_CONDS: dict[str, set[str]] = {}
for _key, _code in {**judge.PERSON_CODES, **judge.HOUSE_CODES}.items():
    for _c in _code if isinstance(_code, tuple) else (_code,):
        CODE_CONDS.setdefault(_c, set()).add(_key)
CODE_CONDS["JA0412"] = {"housing.no_house"}
CODE_NAMES = {"JA0301": "난임", "JA0302": "임산부", "JA0303": "출산 · 입양", "JA0313": "농업인", "JA0314": "어업인",
              "JA0315": "축산업인", "JA0316": "임업인", "JA0320": "대학생", "JA0326": "근로자", "JA0327": "구직자",
              "JA0328": "장애인", "JA0329": "국가보훈", "JA0330": "질병 · 환자", "JA0401": "다문화",
              "JA0402": "북한이탈주민", "JA0403": "한부모 · 조손", "JA0404": "1인가구", "JA0411": "다자녀",
              "JA0412": "무주택"}
TARGET_CODES = ["JA0301", "JA0302", "JA0303", "JA0313", "JA0314", "JA0315", "JA0316", "JA0320", "JA0326", "JA0327",
                "JA0328", "JA0329", "JA0330"]
HOUSE_CODES = ["JA0401", "JA0402", "JA0403", "JA0404", "JA0411", "JA0412"]
FEW = 4          # 대상 코드가 이 개수 이하로만 Y 일 때만 '제한'으로 본다 (거의 다 Y 면 누구나와 같음)
SLACK = 1        # 나이 코드와 뽑은 나이의 차이를 이만큼은 봐준다


def _compact(text: str) -> str:
    """띄어쓰기 · 줄바꿈 · 문장부호 차이는 무시하고 비교한다"""
    return re.sub(r"[\s·ㆍ,.()\[\]「」『』\"'“”‘’○ㅇ※\-~∼]", "", text or "")


def _numbers(text: str) -> set[int]:
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text or "")}


def _number_ok(value: int, nums: set[int], *, years_to_months: bool = False) -> bool:
    """값이 근거 숫자 그대로거나 미만(-1) · 초과(+1)로 바꾼 것인지. 거주 기간은 년을 개월로 바꾼 것도"""
    if {value, value + 1, value - 1} & nums:
        return True
    return years_to_months and value % 12 == 0 and value // 12 in nums


def _keys(lines: list[dict], *, required_only: bool = True) -> set[str]:
    """뽑은 조건의 type.value (필수 줄만)"""
    return {f"{c['type']}.{c.get('value')}" for line in lines if not (required_only and line["preferential"])
            for c in line["conds"]}


def _check_lines(source: str, lines: list[dict]) -> list[dict]:
    issues = []
    whole = _compact(source)
    for i, line in enumerate(lines):
        quote = _compact(line["text"])
        if quote and quote not in whole:
            issues.append({"kind": "근거 없음", "line": i, "msg": f"원문에 없는 구절: {line['text']}"})
        nums = _numbers(line["text"])
        for c in line["conds"]:
            if c["type"] == "age" and "value" not in c:
                for f in ("min", "max"):
                    if f in c and nums and not _number_ok(c[f], nums):
                        issues.append({"kind": "숫자 다름", "line": i, "msg": f"나이 {f} {c[f]} ↔ 근거 숫자 {sorted(nums)}"})
            elif c["type"] == "income" and nums and "분의" not in line["text"] and not _number_ok(c["max"], nums):
                issues.append({"kind": "숫자 다름", "line": i, "msg": f"소득 {c['max']}% ↔ 근거 숫자 {sorted(nums)}"})
            elif c["type"] == "residence" and nums and not _number_ok(c["min_months"], nums, years_to_months=True):
                issues.append({"kind": "숫자 다름", "line": i, "msg": f"거주 {c['min_months']}개월 ↔ 근거 숫자 {sorted(nums)}"})
        if not line["conds"] and not line["open"] and not line["preferential"]:
            issues.append({"kind": "못 바꾼 줄", "line": i, "msg": line["text"]})
    return issues


def _check_codes(codes: dict, lines: list[dict]) -> list[dict]:
    """정부24 지원조건 코드와 대조한다 (서비스 전체 기준이라 줄 번호 없음)"""
    issues = []
    required = [line for line in lines if not line["preferential"]]
    ages = [c for line in required for c in line["conds"] if c["type"] == "age"]
    lo, hi = codes.get("JA0110"), codes.get("JA0111")
    if lo is not None and hi is not None and (lo > 0 or hi < 100):
        ranged = [c for c in ages if "value" not in c]
        if not ages:
            issues.append({"kind": "코드와 다름", "line": None, "msg": f"코드는 만 {lo}~{hi}세인데 나이 조건을 못 뽑음"})
        for c in ranged:
            if ("min" in c and abs(c["min"] - lo) > SLACK) or ("max" in c and abs(c["max"] - hi) > SLACK):
                issues.append({"kind": "코드와 다름", "line": None,
                               "msg": f"코드는 만 {lo}~{hi}세, 뽑은 건 {c.get('min', '')}~{c.get('max', '')}세"})
    bands = [k for k in INCOME_BANDS if codes.get(k) == "Y"]
    if bands and len(bands) < len(INCOME_BANDS):
        top_lo, top_hi = INCOME_BANDS[bands[-1]]
        incomes = [c["max"] for line in required for c in line["conds"] if c["type"] == "income"]
        assisted = any(c["type"] == "assistance" for line in required for c in line["conds"])
        if not incomes and not assisted:
            issues.append({"kind": "코드와 다름", "line": None,
                           "msg": f"코드는 소득 제한(중위 {top_hi}% 이하)인데 소득 · 수급 조건을 못 뽑음"})
        for m in incomes:
            if top_hi is not None and not (top_lo <= m <= top_hi):
                issues.append({"kind": "코드와 다름", "line": None, "msg": f"코드는 중위 {top_lo}~{top_hi}% 구간, 뽑은 건 {m}%"})
    found = _keys(lines)
    for group, none in ((TARGET_CODES, TARGET_NONE), (HOUSE_CODES, HOUSE_NONE)):
        on = [k for k in group if codes.get(k) == "Y"]
        if not on or len(on) > FEW or codes.get(none) == "Y":
            continue
        if not any(CODE_CONDS.get(k, set()) & found for k in on):
            names = " · ".join(CODE_NAMES.get(k, k) for k in on)
            issues.append({"kind": "코드와 다름", "line": None, "msg": f"코드는 대상 {names}인데 뽑은 조건에 없음"})
    return issues


def code_open(codes: dict) -> bool:
    """정부24 코드가 대상을 제한하지 않음 (대상 · 가구 코드가 없거나 '해당사항없음'이 Y) — 글로만 조건을 알 수 있는 서비스"""
    for group, none in ((TARGET_CODES, TARGET_NONE), (HOUSE_CODES, HOUSE_NONE)):
        if any(codes.get(k) == "Y" for k in group) and codes.get(none) != "Y":
            return False
    return True


def check(service: dict, codes: dict, lines: list[dict], dropped: list[str]) -> list[dict]:
    """서비스 하나의 뽑은 줄(다듬은 것)을 검토한다. service: 정부24 원본(한글 키), codes: 그 서비스의 지원조건 코드"""
    source = "\n".join(service.get(f) or "" for f in ("지원대상", "선정기준", "신청방법", "접수기관"))
    return ([{"kind": "버린 값", "line": None, "msg": m} for m in dropped]
            + _check_lines(source, lines) + _check_codes(codes or {}, lines))
