"""OpenAI 비전 모델의 구조화 응답 요청을 한 곳에서 처리합니다."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import numpy as np

from config import BOARD_IMAGE_DETAIL, FULL_IMAGE_DETAIL
from image_utils import image_to_data_url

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
    cached = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None)
    try:
        _usage_sink({
            "label": label,
            "model": model,
            "ok": response is not None,
            "input_tokens": getattr(usage, "input_tokens", None),
            "cached_tokens": cached,
            "output_tokens": getattr(usage, "output_tokens", None),
            "seconds": round(seconds, 2),
        })
    except Exception as error:  # noqa: BLE001 - 측정 기록 실패로 탐색을 멈추지 않습니다.
        print(f"[USAGE] 사용량 기록 실패: {error}")


def model_supports_reasoning(model: str) -> bool:
    """모델명이 reasoning effort 파라미터를 지원하는 계열인지 판별합니다."""

    normalized = model.lower()
    return normalized.startswith(("gpt-5", "o1", "o3", "o4"))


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
    """전체 화면과 선택적 보드 확대본을 보내 구조화된 응답을 받습니다(플레이 분석/구조 조사 공용).

    full_image_detail: 첫 이미지의 detail을 이번 요청만 바꿉니다(탭 확대 재확인은 항상 high)."""

    total_started = time.perf_counter()
    encode_started = time.perf_counter()
    content: list[dict[str, Any]] = [
        {"type": "input_text", "text": prompt},
        {
            "type": "input_image",
            "image_url": image_to_data_url(full_image),
            "detail": full_image_detail or FULL_IMAGE_DETAIL,
        },
    ]
    if board_image is not None:
        content.extend([
            {"type": "input_text", "text": board_note},
            {
                "type": "input_image",
                "image_url": image_to_data_url(board_image),
                "detail": BOARD_IMAGE_DETAIL,
            },
        ])
    encode_elapsed = time.perf_counter() - encode_started

    request: dict[str, Any] = {
        "model": model,
        "max_output_tokens": max_output_tokens,
        "input": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
        "text_format": text_format,
    }
    if model_supports_reasoning(model):
        request["reasoning"] = {"effort": "minimal"}

    api_started = time.perf_counter()
    response = None
    try:
        response = client.responses.parse(**request)
    finally:
        api_elapsed = time.perf_counter() - api_started
        print(
            f"[{timing_label}] "
            f"image_encode={encode_elapsed:.2f}s, "
            f"api={api_elapsed:.2f}s, "
            f"total={time.perf_counter() - total_started:.2f}s"
        )
        _report_usage(timing_label, model, response, api_elapsed)
    if response.output_parsed is None:
        raise RuntimeError(missing_response_message)
    return response.output_parsed
