"""모델별 차이(키, 주소, 추론 설정, 좌표 형식)를 모아 둔 표와, 그 표를 쓰는 작은 함수들입니다.

모든 회사를 OpenAI SDK의 chat.completions 하나로 부릅니다. 새 모델은 MODEL_SPECS에 한 줄을 더하면 됩니다.
설정 파일(config)을 import하지 않으므로 베이스라인 실행 스크립트도 그대로 씁니다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from openai import OpenAI

# 429(분당 한도)에 run이 끊기지 않게 SDK 기본(2번)보다 늘립니다. 세 시스템이 같은 값을 씁니다.
MAX_RETRIES = 8


@dataclass(frozen=True)
class ModelSpec:
    key_env: str
    base_url: str | None = None  # None이면 OpenAI
    reasoning: str | None = None  # reasoning_effort. None이면 보내지 않습니다
    relative_coords: bool = False  # 좌표를 픽셀이 아니라 0~1000 비율로 답하는 모델
    schema_in_prompt: bool = False  # json_schema를 쓰면 빈 답([])이 잦아, json_object로 받고 스키마는 프롬프트에 적습니다
    max_retries: int = MAX_RETRIES  # 사이마다 SDK가 0.5초부터 두 배씩, 최대 8초 쉽니다
    provider: str = ""  # OpenRouter에서 이 제공사로만 보냅니다(제공사마다 양자화가 달라질 수 있음)


# 모델 이름의 앞부분 -> 설정. 위에서부터 처음 맞는 것을 씁니다.
MODEL_SPECS = {
    "qwen": ModelSpec(
        "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1",
        reasoning="none", relative_coords=True, schema_in_prompt=True, provider="alibaba/us-east-1",
        max_retries=50,  # 이 지점은 여럿이 쓰는 한도라 429가 잦습니다(12-26). 거절 응답이 약 5초라 10분쯤 버팁니다
    ),
    "gemini": ModelSpec(
        "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/",
        reasoning="low", relative_coords=True,  # Gemini 4 Hydrogen은 추론을 끌 수 없어 가장 낮은 low
    ),
    "gpt-6": ModelSpec("OPENAI_API_KEY", reasoning="none"),
    "gpt-5": ModelSpec("OPENAI_API_KEY", reasoning="minimal"),  # 플레이 분석 기본값(OPENAI_MODEL)
}
DEFAULT_SPEC = ModelSpec("OPENAI_API_KEY")


def spec_for(model: str) -> ModelSpec:
    name = model.lower()
    return next((spec for prefix, spec in MODEL_SPECS.items() if name.startswith(prefix)), DEFAULT_SPEC)


def connection(model: str) -> dict[str, str | None]:
    """이 모델의 api_key와 base_url. 키가 없으면 어떤 환경변수가 비었는지 알리고 멈춥니다."""
    spec = spec_for(model)
    api_key = os.getenv(spec.key_env)
    if not api_key:
        raise SystemExit(f"[API] {model}을(를) 쓰려면 .env에 {spec.key_env}가 필요합니다.")
    return {"api_key": api_key, "base_url": spec.base_url}


def make_client(model: str) -> OpenAI:
    return OpenAI(**connection(model), max_retries=spec_for(model).max_retries)


def request_args(model: str) -> dict:
    """chat.completions 요청에 더할 추론 설정과 제공사 고정(OpenAI SDK 인자 형식)."""
    spec = spec_for(model)
    args: dict = {"reasoning_effort": spec.reasoning} if spec.reasoning else {}
    if spec.provider:
        only = {"only": [spec.provider], "allow_fallbacks": False, "require_parameters": True}
        args["extra_body"] = {"provider": only}
    return args


# -- 좌표 ----------------------------------------------------------------------


def coord_size(model: str, width: int, height: int) -> tuple[int, int]:
    """모델이 답하는 좌표의 범위. 픽셀 모델은 이미지 크기, 비율 모델은 1000 x 1000."""
    return (1000, 1000) if spec_for(model).relative_coords else (width, height)


def coord_rule(model: str) -> str:
    """프롬프트에 적을 좌표 형식."""
    if spec_for(model).relative_coords:
        return "0~1000 비율 좌표(왼쪽 위가 0,0이고 오른쪽 아래가 1000,1000)"
    return "픽셀 좌표"


def to_pixels(model: str, x: float, y: float, width: int, height: int) -> tuple[float, float]:
    """모델이 답한 좌표를 이미지 픽셀로."""
    range_x, range_y = coord_size(model, width, height)
    return x * width / range_x, y * height / range_y


def from_pixels(model: str, x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """이미지 픽셀을 모델이 쓰는 좌표로."""
    range_x, range_y = coord_size(model, width, height)
    return round(x * range_x / width), round(y * range_y / height)
