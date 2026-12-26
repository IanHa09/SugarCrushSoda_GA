"""비전 모델의 구조화 응답 요청을 한 곳에서 처리합니다(회사별 차이는 models.py)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import numpy as np
from openai import pydantic_function_tool
from pydantic import ValidationError

from config import BOARD_IMAGE_DETAIL, FULL_IMAGE_DETAIL
from image_utils import image_to_data_url
from models import request_args, spec_for

# 응답 상한에 더하는 여유. 추론 토큰도 상한에 포함되고 모델마다 JSON 길이가 달라, 답이 잘리지 않게 넉넉히 둡니다.
OUTPUT_HEADROOM = 4000
# 답이 스키마와 맞지 않으면(빈 답·잘린 답 포함) 한 번만 다시 묻습니다.
MAX_ATTEMPTS = 2


class MalformedAnswer(RuntimeError):
    """다시 물어도 답이 스키마와 맞지 않습니다. API 오류와 달리 다음 화면에서는 될 수 있습니다."""


# LLM 호출마다 사용량 한 건(dict)을 받는 함수. autodrive가 채점용 기록을 남길 때만 켭니다(usage_sink).
_usage_sink: Callable[[dict[str, Any]], None] | None = None


@contextmanager
def usage_sink(sink: Callable[[dict[str, Any]], None]) -> Iterator[None]:
    """이 블록 안에서 일어난 LLM 호출의 사용량(모델·토큰·시간)을 sink로 보냅니다."""

    global _usage_sink
    previous, _usage_sink = _usage_sink, sink
    try:
        yield
    finally:
        _usage_sink = previous


def _report_usage(label: str, model: str, response, seconds: float) -> None:
    """응답의 토큰 사용량을 sink로 보냅니다. 기록이 실패해도 요청 결과는 그대로입니다."""

    if _usage_sink is None:
        return
    usage = getattr(response, "usage", None)
    prompt_tokens = getattr(usage, "prompt_tokens", None)
    cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None)
    # 추론 토큰을 completion_tokens에 넣지 않는 회사가 있어 전체에서 입력을 빼서 셉니다.
    output_tokens = usage.total_tokens - prompt_tokens if usage is not None else None
    try:
        _usage_sink({
            "label": label,
            "model": model,
            "ok": response is not None,
            "input_tokens": prompt_tokens,
            "cached_tokens": cached,
            "output_tokens": output_tokens,
            "seconds": round(seconds, 2),
        })
    except Exception as error:  # noqa: BLE001 - 측정 기록 실패로 탐색을 멈추지 않습니다.
        print(f"[USAGE] 사용량 기록 실패: {error}")


def check_api(client, model: str) -> str | None:
    """run을 시작하기 전에 아주 짧은 요청 한 번으로 키·잔액·모델 이름을 확인합니다. 문제가 있으면 그 이유를 돌려줍니다.

    잔액 부족은 429로 와서 기본 재시도 뒤에야 run이 끊기므로(12-17), 재시도 없이 바로 확인합니다.
    OpenRouter는 잔액 부족이 402이고 429는 잠깐의 한도 초과라, 429에 run을 못 시작하지 않게 재시도합니다."""

    spec = spec_for(model)
    try:
        client.with_options(max_retries=spec.max_retries if spec.provider else 0, timeout=30).chat.completions.create(
            model=model, messages=[{"role": "user", "content": "ping"}], **request_args(model),
        )
    except Exception as error:  # noqa: BLE001 - 어떤 오류든 실험을 시작하지 않을 이유입니다.
        return f"API 확인 실패({model}): {error}"
    return None


def _image_part(image: np.ndarray, detail: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": image_to_data_url(image), "detail": detail}}


def request_structured_vision(
    client,
    *,
    model: str,
    system_prompt: str,
    prompt: str,
    full_image: np.ndarray,
    board_image: np.ndarray | None,
    board_note: str,
    text_format,
    max_output_tokens: int,
    timing_label: str,
    missing_response_message: str,
    full_image_detail: str | None = None,
):
    """전체 화면과 선택적 보드 확대본을 보내 text_format(pydantic 모델)으로 답을 받습니다(플레이 분석/구조 조사 공용).

    full_image_detail: 첫 이미지의 detail을 이번 요청만 바꿉니다(탭 확대 재확인은 항상 high)."""

    schema = pydantic_function_tool(text_format)["function"]["parameters"]
    response_format: dict[str, Any] = {
        "type": "json_schema",
        "json_schema": {"name": text_format.__name__, "strict": True, "schema": schema},
    }
    if spec_for(model).schema_in_prompt:
        prompt += f"\n아래 JSON 스키마에 맞는 JSON 객체 하나만 답한다.\n{json.dumps(schema, ensure_ascii=False)}\n"
        response_format = {"type": "json_object"}

    content = [{"type": "text", "text": prompt}, _image_part(full_image, full_image_detail or FULL_IMAGE_DETAIL)]
    if board_image is not None:
        content += [{"type": "text", "text": board_note}, _image_part(board_image, BOARD_IMAGE_DETAIL)]
    request: dict[str, Any] = {
        "model": model,
        "max_completion_tokens": max_output_tokens + OUTPUT_HEADROOM,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
        "response_format": response_format,
        **request_args(model),
    }

    for attempt in range(1, MAX_ATTEMPTS + 1):
        started = time.perf_counter()
        response = None
        try:
            response = client.chat.completions.create(**request)
        finally:
            seconds = time.perf_counter() - started
            print(f"[{timing_label}] api={seconds:.2f}s")
            _report_usage(timing_label, model, response, seconds)
        try:
            return text_format.model_validate_json(response.choices[0].message.content or "")
        except ValidationError as error:
            print(f"[{timing_label}] 답 형식이 맞지 않습니다({attempt}/{MAX_ATTEMPTS}): {error.errors()[0]['msg']}")
    raise MalformedAnswer(missing_response_message)
