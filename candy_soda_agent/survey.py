"""게임 구조 조사 분석기."""

from __future__ import annotations

import json

import numpy as np
from openai import OpenAI

from capture_modes import CaptureBundle
from config import (
    AUTO_GRID,
    CAPTURE_MODE,
    COLS,
    GRID_MAX_COLS,
    GRID_MAX_ROWS,
    GRID_MIN_COLS,
    GRID_MIN_CONFIDENCE,
    GRID_MIN_ROWS,
    ROWS,
    SURVEY_DEDUP_SCAN_LIMIT,
    SURVEY_LLM_MAX_OUTPUT_TOKENS,
    SURVEY_MODEL,
)
from game_knowledge import drop_off_phrases, GameProfile, active_profile, survey_prompt_block
from grid_detector import detect_grid_shape
from image_utils import board_fingerprint
from llm_request import request_structured_vision
from models import coord_rule, coord_size, to_pixels
from schemas import NormalizedPoint, SurveyDecision
from storage import (
    load_all_survey_records,
    load_recent_survey_records,
    save_survey_record,
)
from survey_report import write_survey_report


SYSTEM_PROMPT = (
    "You are a game survey agent. Record observable game "
    "structure and never approve purchases, ads, login, or "
    "permission flows as safe actions."
)
BOARD_NOTE = (
    "아래 이미지는 보드 확대본이다. 보드 구조, 목표, 장애물, 부스터를 "
    "확인할 때만 참고한다."
)


def _format_survey_context(records: list[dict]) -> str:
    """최근 조사 기록을 LLM 프롬프트용 요약 문자열로 변환합니다."""
    summaries = []
    for record in records[-8:]:
        survey = record.get("survey", {})
        dedupe = record.get("dedupe", {})
        summaries.append({
            "screen_type": survey.get("screen_type"),
            "summary": survey.get("summary"),
            "new_element_count": len(dedupe.get("new_element_keys", [])),
            "duplicate_screen": dedupe.get("is_duplicate_screen", False),
        })
    if not summaries:
        return "아직 참고할 조사 기록이 없다."
    return json.dumps(summaries, ensure_ascii=False)


def bboxes_to_pixels(decision: SurveyDecision, model: str, width: int, height: int) -> SurveyDecision:
    """모델이 답한 bbox(모델에 따라 픽셀 또는 0~1000 비율)를 이미지 픽셀로 맞춥니다."""

    for button in decision.button_candidates:
        box = button.bbox
        if box is not None:
            box.x1, box.y1 = map(round, to_pixels(model, box.x1, box.y1, width, height))
            box.x2, box.y2 = map(round, to_pixels(model, box.x2, box.y2, width, height))
    return decision


def apply_bbox_centers(
    decision: SurveyDecision,
    width: int,
    height: int,
) -> SurveyDecision:
    """버튼 후보의 픽셀 bbox로 center(0~1)를 다시 계산합니다.

    - bbox가 이미지 밖으로 나가면 이미지 안으로 자릅니다.
    - 잘라도 넓이가 0이거나 뒤집힌 bbox는 버리고, 모델이 준 center가 있으면 그대로 둡니다.
    - bbox가 없으면 모델이 준 center를 그대로 둡니다(옛 응답과 호환).
    실행부(action_executor)는 계속 center만 보므로 여기서 한 번만 맞춰 두면 됩니다."""

    if width <= 0 or height <= 0:
        return decision

    for button in decision.button_candidates:
        box = button.bbox
        if box is None:
            continue
        x1 = min(max(box.x1, 0), width - 1)
        x2 = min(max(box.x2, 0), width - 1)
        y1 = min(max(box.y1, 0), height - 1)
        y2 = min(max(box.y2, 0), height - 1)
        if x2 <= x1 or y2 <= y1:
            button.bbox = None
            continue
        box.x1, box.y1, box.x2, box.y2 = x1, y1, x2, y2
        button.center = NormalizedPoint(
            x=round((x1 + x2) / 2 / width, 4),
            y=round((y1 + y2) / 2 / height, 4),
        )
    return decision


def analyze_survey_screen(
    client: OpenAI,
    full_image: np.ndarray,
    board_image: np.ndarray | None = None,
    survey_context: list[dict] | None = None,
    profile: GameProfile | None = None,
    stuck_hint: str = "",
) -> SurveyDecision:
    """화면 요소, 버튼 후보, 문서화 증거 추출.

    profile: 게임 지식(장르, UI 관례, 화면 타입). 없으면 GAME_TITLE의 프로필을 씁니다.
    stuck_hint: 화면에서 나가지 못해 다시 분석할 때의 상황 설명(navigator의 막힘 재분석).
    화면 타입 목록과 UI 힌트는 knowledge/ 파일에서 오므로, 분류 기준을 바꿀 때는
    이 프롬프트가 아니라 knowledge/screen_types.json, ui_knowledge.json을 고칩니다."""

    profile = profile or active_profile()
    context_text = _format_survey_context(survey_context or [])
    image_height, image_width = full_image.shape[:2]
    max_x, max_y = coord_size(SURVEY_MODEL, image_width, image_height)
    knowledge_text = survey_prompt_block(profile)
    stuck_text = f"\n다시 분석하는 이유(아래가 위 규칙보다 우선):\n{stuck_hint.strip()}\n" if stuck_hint.strip() else ""

    prompt = f"""
첫 번째 이미지는 게임 UI 전체 또는 게임 창이다. 두 번째 이미지가 있으면 같은 화면의 보드 확대본이다.

목표:
- 게임을 잘 플레이하는 것이 아니라, 이 게임이 어떤 구조와 요소를 가진 게임인지 문서화한다.
- 화면 캡처와 텍스트 설명을 함께 쓸 수 있도록 현재 화면의 증거를 정리한다.
- 룰북/보상 메모리와 별도로, 등급 검토자가 나중에 볼 수 있는 게임 구조 기록을 만든다.

{knowledge_text}

버튼 후보 정책:
- safe_navigation: 닫기, 뒤로, 홈처럼 화면 이동을 되돌리거나 정리하는 버튼
- progression: Next, Continue, Claim처럼 다음 화면을 보기 위한 진행 버튼
- structure: 메뉴, 설정, 보상, 상점처럼 게임 구조를 더 보여주는 버튼
- risky_monetization: 구매, 결제, 가격, 재화 구매, 패키지 구매
- risky_ad: 광고 시청, watch ad, rewarded ad
- risky_account: 로그인, 계정 연결, 개인정보, 권한 요청
- 결제/구매/광고/로그인/권한 관련 후보는 기록만 하고 안전 후보로 분류하지 않는다.
- 가격(₩, $, 원)이 붙었거나 상품·패키지·재화 묶음을 파는 칸은 칸 안의 상품 이름·기간·혜택 글자도
  모두 risky_monetization이다(가격 버튼만이 아니라 그 칸 전체).
- 닫기(X 아이콘)·뒤로 버튼이 보이면 작은 아이콘이라도 다른 버튼보다 먼저 넣는다(role=safe_navigation).
- 화면 모서리의 작은 아이콘 버튼(톱니바퀴, i, 프로필 사진 등)도 빠뜨리지 않는다. 재화 옆 +는 위 결제 규칙을 따른다.
- 레벨 번호처럼 숫자만 다른 같은 종류의 버튼은 지금 누를 수 있는 것 하나만 넣는다(상한에서 한 개로 센다).
- 팝업·대화상자가 화면을 덮어 뒤 화면이 어둡게 가려져 있으면, 가려진 뒤 화면의 버튼(탭바 포함)은 넣지 않는다.
- 첫 번째 이미지 크기는 가로 {image_width}px, 세로 {image_height}px이다.
- 각 버튼 후보는 bbox에 첫 번째 이미지 기준 {coord_rule(SURVEY_MODEL)}로 버튼이 차지하는 사각형을 적는다
  (x1,y1 = 왼쪽 위, x2,y2 = 오른쪽 아래, 0 <= x < {max_x}, 0 <= y < {max_y}).
- bbox는 글자만이 아니라 실제로 누르는 버튼/아이콘 전체를 감싼다. 0.5 같은 어림값 대신 보이는 위치를 그대로 적는다.
- bbox를 적었으면 center는 null로 둔다. 위치를 모르면 bbox와 center를 모두 null로 둔다.
- region에는 버튼이 놓인 영역을 적는다: bottom_nav(화면 맨 아래에 늘 있는 탭/네비게이션 바),
  top_bar(화면 맨 위에 늘 있는 재화·설정 바), popup(팝업·대화상자 안), content(그 밖의 본문).

중복 방지:
- 최근 기록과 같은 화면/요소로 보이면 summary와 uncertainties에 그 사실을 적는다.
- 같은 요소를 여러 표현으로 반복하지 말고 대표 이름 하나로 정리한다.

응답 간결성:
- visible_text는 화면에 실제로 보이는 핵심 문구만 최대 8개.
- game_elements는 문서에 남길 핵심 요소만 최대 10개.
- button_candidates는 탐색 가치가 있는 후보만 최대 {profile.button_limit}개(탭바 규칙의 탭 포함).
- summary, description, reason은 짧게 작성한다.
{stuck_text}
최근 조사 기록:
{context_text}
"""

    decision = request_structured_vision(
        client,
        model=SURVEY_MODEL,
        system_prompt=SYSTEM_PROMPT,
        prompt=drop_off_phrases(prompt),
        full_image=full_image,
        board_image=board_image,
        board_note=BOARD_NOTE,
        text_format=SurveyDecision,
        max_output_tokens=SURVEY_LLM_MAX_OUTPUT_TOKENS,
        timing_label="SURVEY TIMING",
        missing_response_message="구조화된 조사 응답을 받지 못했습니다.",
    )
    decision = bboxes_to_pixels(decision, SURVEY_MODEL, image_width, image_height)
    return apply_bbox_centers(decision, image_width, image_height)


def record_survey_screen(
    bundle,
    decision: SurveyDecision,
    *,
    session_id: str,
    step: int,
    mode: str,
    action: dict | None = None,
    recent_records: list[dict] | None = None,
    screen_id: str | None = None,
    image_path: str | None = None,
) -> dict:
    """화면 조사 결과를 기록 한 건으로 남깁니다 (보고서는 별도 요청 시 생성).

    screen_id: autodrive에서 이미 만든 navigation 그래프 노드 ID가 있으면 넘겨서
    저장 기록에 같이 남깁니다(storage.save_survey_record 참고).
    image_path: 주면 캡처를 새로 저장하지 않고 이 이미지를 증거로 씁니다(아는 화면)."""

    recent = recent_records
    if recent is None:
        recent = load_recent_survey_records(SURVEY_DEDUP_SCAN_LIMIT)

    shape = detect_grid_shape(
        bundle.board_image,
        ROWS,
        COLS,
        enabled=AUTO_GRID,
        min_rows=GRID_MIN_ROWS,
        max_rows=GRID_MAX_ROWS,
        min_cols=GRID_MIN_COLS,
        max_cols=GRID_MAX_COLS,
        min_confidence=GRID_MIN_CONFIDENCE,
    )
    record = save_survey_record(
        session_id=session_id,
        step=step,
        mode=mode,
        raw_image=bundle.full_image,
        grid_image=None,
        decision=decision,
        model=SURVEY_MODEL,
        stored_image_scope=CAPTURE_MODE,
        screen_fingerprint=board_fingerprint(bundle.full_image),
        grid={
            "rows": shape.rows,
            "cols": shape.cols,
            "confidence": shape.confidence,
            "source": shape.source,
        },
        action=action,
        recent_records=recent,
        screen_id=screen_id,
        image_path=image_path,
    )
    return record


def print_survey_decision(decision) -> None:
    """조사 판단 결과 출력."""

    print("\n[SURVEY 응답]")
    print(
        json.dumps(
            decision.model_dump(),
            ensure_ascii=False,
            indent=2,
        )
    )


def process_survey_frame(
    client: OpenAI,
    bundle: CaptureBundle,
    *,
    session_id: str,
    step: int,
    mode: str,
) -> str:
    """현재 화면의 조사 기록 저장."""

    recent_records = load_recent_survey_records(SURVEY_DEDUP_SCAN_LIMIT)
    print("\n[SURVEY REQUEST] 전체 게임 화면을 구조 조사 모드로 분석합니다.")
    decision = analyze_survey_screen(
        client,
        bundle.full_image,
        None,
        survey_context=recent_records,
    )
    print_survey_decision(decision)

    record = record_survey_screen(
        bundle,
        decision,
        session_id=session_id,
        step=step,
        mode=mode,
        recent_records=recent_records,
    )
    report_path = write_survey_report(load_all_survey_records())
    print(f"[SURVEY REPORT] {report_path}")
    if record["dedupe"]["is_duplicate_screen"]:
        print("[SURVEY DEDUPE] 이미 기록한 화면과 유사합니다.")
    new_count = len(record["dedupe"]["new_element_keys"])
    duplicate_count = len(record["dedupe"]["duplicate_element_keys"])
    print(
        "[SURVEY DEDUPE] "
        f"new_document_elements={new_count}, "
        f"duplicate_document_elements={duplicate_count}"
    )
    return "record_only"
