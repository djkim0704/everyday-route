"""서비스 글에서 조건 뽑기. 룰은 api/app/rules/extract.json 하나 (코드는 룰대로만 뽑는다).

extract(service) → 줄 목록. 줄 하나 = '그리고' 하나:
  {"text": 줄 글, "mode": "any" | "all", "preferential": bool, "conds": [{"type", "value" 또는 min·max 등}]}
  - mode any: 줄 안 조건 중 하나만 맞으면 됨 (나열 표시 or_marks 가 있을 때), all: and_words 가 있거나 나열 표시가 없을 때
  - open: 줄에 '누구나' 류 말이 있으면 True (그 줄은 누구나 대상)
  - conds 가 빈 줄은 룰로 못 바꾼 글 (판정에서 '기타')
"""
import json
import re
from functools import lru_cache
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent / "rules" / "extract.json"
MIN_LINE = 6   # 이보다 짧은 줄("지원대상 :" 같은 머리말)은 버린다


@lru_cache(maxsize=1)
def rules() -> dict:
    """extract.json 을 읽고 정규식을 미리 컴파일해 둔다"""
    r = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    for c in r["conditions"].values():
        for p in c.get("patterns", []):
            p["_re"] = re.compile(p["re"])
    marks = sorted(r["split"]["line_marks"], key=len, reverse=True)
    r["_split"] = re.compile("|".join(re.escape(m) for m in marks))
    for p in r["open"].get("patterns", []):
        p["_re"] = re.compile(p["re"])
    return r


def _included(line: str, word: str) -> bool:
    """단어가 나오는 자리마다 바로 뒤에 '포함' 류 말이 있으면 True (제한이 아니라 포함)"""
    inc = rules()["include"]
    for m in re.finditer(re.escape(word), line):
        after = line[m.end(): m.end() + inc["after_chars"]]
        if not any(w in after for w in inc["words"]):
            return False
    return True


def is_open(line: str) -> bool:
    """줄이 누구나 대상인지 ('전 국민', '모든 구민', '… , 일반')"""
    o = rules()["open"]
    return any(w in line for w in o["words"]) or any(p["_re"].search(line) for p in o.get("patterns", []))


def _won(text: str) -> int:
    """'1억 3천만원' · '8,000만 원' · '5천만' → 원"""
    t = text.replace(",", "").replace(" ", "").replace("원", "")
    total, m = 0, re.match(r"(?:(\d+(?:\.\d+)?)억)?(?:(\d+)천)?(?:(\d+)백)?(\d+)?만?$", t)
    if not m:
        return 0
    eok, cheon, baek, man = m.groups()
    if eok:
        total += float(eok) * 100_000_000
    if cheon:
        total += int(cheon) * 10_000_000
    if baek:
        total += int(baek) * 1_000_000
    if man:
        total += int(man) * (10_000 if t.endswith("만") or cheon or eok else 1)
    return int(total)


def _months(text: str) -> int:
    """'6개월' → 6, '1년' → 12"""
    n = int(re.match(r"\d+", text).group())
    return n * 12 if "년" in text else n


def _value(name: str, raw) -> int | str:
    """이름 끝으로 값 모양을 정한다: *_won 원, *_months 개월, min·max 숫자, 그 밖에는 글 그대로"""
    if not isinstance(raw, str):
        return raw
    if name.endswith("_won"):
        return _won(raw)
    if name.endswith("_months"):
        return _months(raw)
    if name in ("min", "max"):
        return int(raw)
    return raw


def extract_line(line: str) -> list[dict]:
    """줄 하나에서 룰에 걸리는 조건을 모두 뽑는다 (같은 조건은 한 번만)"""
    found: list[dict] = []
    for ctype, c in rules()["conditions"].items():
        if any(w in line for w in c.get("ignore_line_words", [])):
            continue
        for p in c.get("patterns", []):
            for m in p["_re"].finditer(line):
                v = {k: _value(k, x) for k, x in m.groupdict().items() if x}
                v.update(p.get("set", {}))
                for k, d in p.get("adjust", {}).items():
                    if k in v:
                        v[k] += d
                found.append({"type": ctype, **v})
        for value, w in c.get("words", {}).items():
            if any(word in line and not _included(line, word) for word in w["words"]):
                found.append({"type": ctype, "value": value})
    seen, out = set(), []
    for f in found:
        key = json.dumps(f, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def extract(service: dict) -> list[dict]:
    """서비스 하나의 조건 줄 목록 (같은 글의 줄은 한 번만)"""
    r = rules()
    text = "\n".join(service.get(f) or "" for f in r["source_fields"])
    lines, seen = [], set()
    for raw in r["_split"].split(text):
        line = " ".join(raw.split()).strip(" .:")
        if len(line) < MIN_LINE or line in seen:
            continue
        seen.add(line)
        conds = extract_line(line)
        many = len({c["type"] for c in conds}) > 1
        is_and = many and (any(w in line for w in r["split"]["and_words"])
                           or not any(m in line for m in r["split"]["or_marks"]))
        lines.append({"text": line, "mode": "all" if is_and else "any", "open": is_open(line),
                      "preferential": any(w in line for w in r["preferential"]["words"]), "conds": conds})
    return lines


def normalize(lines: list) -> list[dict]:
    """LLM 이 뽑은 줄을 extract() 와 같은 모양으로 다듬는다. extract.json 에 없는 종류 · 값 · 필드는 버리고,
    필드가 하나도 안 남은 조건도 버린다 (그 줄은 conds 가 비면 판정에서 '기타')"""
    conds_rules = rules()["conditions"]
    out = []
    for line in lines if isinstance(lines, list) else []:
        if not isinstance(line, dict):
            continue
        conds = []
        for c in line.get("conds") or []:
            spec = conds_rules.get(c.get("type")) if isinstance(c, dict) else None
            if not spec:
                continue
            kept = {"type": c["type"]}
            for f in spec["fields"]:
                v = c.get(f)
                if f == "value":
                    if v in spec.get("words", {}):
                        kept[f] = v
                elif f == "area":
                    if isinstance(v, str) and v.strip():
                        kept[f] = v.strip()
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    kept[f] = int(v)
            if len(kept) > 1 and kept not in conds:
                conds.append(kept)
        out.append({"text": str(line.get("text") or "")[:80], "mode": "all" if line.get("mode") == "all" else "any",
                    "open": bool(line.get("open")), "preferential": bool(line.get("preferential")), "conds": conds})
    return out


def normalize_places(places) -> list[str]:
    """LLM 이 고른 신청할 곳 종류를 extract.json places 에 있는 것만 남긴다 (없으면 other)"""
    known = rules()["places"]["values"]
    out = list(dict.fromkeys(p for p in places or [] if isinstance(p, str) and p in known))
    return out or ["other"]


def find_places(service: dict) -> list[str]:
    """LLM 없이 신청방법 · 접수기관 글에서 단어로 신청할 곳 종류를 찾는다 (LLM 실패 · 정규식 모드)"""
    text = " ".join(service.get(f) or "" for f in rules()["place_fields"])
    found = [k for k, v in rules()["places"]["values"].items() if any(w in text for w in v["words"])]
    return normalize_places(found)
