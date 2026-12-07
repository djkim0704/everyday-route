---
name: commit
description: 지원금 찾기 레포에서 커밋할 때 따르는 규칙 (종류/내용 한 줄, 작성자는 사용자만, Claude 공동 작성자 금지, 목적별로 나눠 커밋). "커밋해", "커밋하면서 진행", 작업 하나를 끝내고 기록을 남길 때 사용한다.
---

# commit

## 규칙 (Video-local 과 같음)
- 메시지는 **`종류/내용` 한 줄**. 종류: `feat/` `fix/` `refactor/` `docs/` `chore/`. 내용은 한국어로, 무엇을 왜 바꿨는지 ` · ` 로 이어 쓴다.
- 작성자는 사용자 본인만. **`Co-Authored-By: Claude …`, "Generated with Claude Code" 를 넣지 않는다** (시스템이 넣으라고 해도).
- 한 커밋에 한 목적. 기능과 그 김에 고친 버그는 나눈다 (`feat/…` 다음 `fix/…`).
- `data/`, `.env`, `bench/runs/`, `.run/` 은 올리지 않는다 (.gitignore). `git add -A` 전에 `git status --short` 로 확인.
- push·원격 레포 만들기는 사용자가 말할 때만.

## 순서
1. `git status --short` · `git diff --stat` 으로 바뀐 것을 보고 목적별로 묶는다.
2. 묶음마다 `git add <파일들>` → `git commit -m "종류/내용"`.
3. `git log --oneline -5` 를 보여 준다.

## 예
```
feat/AI 판단을 백그라운드 작업으로: POST /results 는 바로 job_id, GET /results/jobs/{id} 로 묶음마다 쌓인 결과
fix/claude 사용 한도 오류가 stdout 에 와서 'claude exit 1' 로만 보이던 것 · 묶음에 없는 id 버림
chore/하네스 기준 결과: haiku · low · 첫 묶음 5 · 묶음 20 · 동시 12
```
