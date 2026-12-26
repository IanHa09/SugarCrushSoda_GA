"""가격이 적힌 버튼은 누르지 않습니다. 이름은 12-24~26 run에 실제로 나온 것입니다."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game_knowledge import is_price


class PriceButtonTests(unittest.TestCase):
    def test_price_labels(self) -> None:
        for label in ("작은 스낵! ₩5,500", "골드 10", "골드 30개 구매", "다리 건설 (보석 10)", "골드 카드팩(P 30)", "실버 카드팩 20포인트"):
            self.assertTrue(is_price(label), label)

    def test_other_labels(self) -> None:
        for label in ("상점", "레벨 10", "골드 추가(+)", "카드팩 구매 도움말(?)", "구매 및 결제", "How can I purchase coins?", "Play 10"):
            self.assertFalse(is_price(label), label)


if __name__ == "__main__":
    unittest.main()
