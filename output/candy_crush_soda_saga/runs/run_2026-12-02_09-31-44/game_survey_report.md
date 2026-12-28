# Game Structure Survey

이 문서는 `game_survey.jsonl`의 화면 캡처와 구조화된 조사 기록으로 생성되었습니다.

## Overview

- Game: Candy Crush Soda Saga (장르: 매치3 퍼즐)
- Survey records: 34
- Unique screen signatures: 5
- Navigation nodes: 5 (화면 타입별: home 1, popup 3, shop 1)
- ⚠️ 화면 파편화 의심: Popup 3개 (기준 3개 이상). 실제로 서로 다른 화면이면 무시해도 되고, 같은 화면이 쪼개진 것이면 아래 Screen Hierarchy에서 대표 이미지를 비교해 확인하세요.

## Game Structure Diagram

Autodrive가 관찰한 실제 화면 전환입니다. 실선은 루트에서 BFS로 만든 계층(트리), 점선은 트리에 들어가지 않은 교차 링크입니다.

```mermaid
flowchart LR
    screen_screen_248f46889195["홈"]
    screen_screen_bf3513328b12["상점"]
    screen_screen_f2d927c001eb["친구"]
    screen_screen_0e43c58cc74a["Popup"]
    screen_screen_a6314d2127c8["활동"]
    screen_screen_248f46889195 -->|"첫째 탭 (상점)"| screen_screen_bf3513328b12
    screen_screen_248f46889195 -->|"둘째 탭 (친구)"| screen_screen_f2d927c001eb
    screen_screen_248f46889195 -->|"다섯째 탭 (활동)"| screen_screen_a6314d2127c8
```

연결선은 실제 전환, `survey only`는 조사 기록에만 있는 화면입니다.
탭 화면은 루트 아래 탭 순서대로 두고, 탭 화면끼리 오간 간선 6개는 그리지 않았습니다(탭바로 어느 탭에서나 서로 갈 수 있음).

## Screen Hierarchy

루트에서 BFS로 투영한 화면 계층입니다.

- **홈** (`home`, visits=6)
  - Evidence: navigation/representatives/screen_248f46889195.png
  - **상점** (`shop`, visits=17) — via '첫째 탭 (상점)'
    - Evidence: navigation/representatives/screen_bf3513328b12.png
  - **친구** (`popup`, visits=3) — via '둘째 탭 (친구)'
    - Evidence: navigation/representatives/screen_f2d927c001eb.png
  - **활동** (`popup`, visits=6) — via '다섯째 탭 (활동)'
    - Evidence: navigation/representatives/screen_a6314d2127c8.png

### 트리에 없는 화면 (루트에서 가는 길을 모름)

관찰은 했지만 루트에서 오는 전환이 기록되지 않아 계층에 넣지 못했습니다. 탐색이 중간에 끊겼거나 화면이 쪼개졌다는 신호입니다.

- **Popup** (`popup`, visits=2)
  - Evidence: navigation/representatives/screen_0e43c58cc74a.png

### Cross Links (트리 밖 간선)

- 없음 — 관찰된 모든 전환이 계층 안에 들어갑니다.

## Persistent UI

여러 화면에 같은 모습·같은 자리로 보이는 UI입니다. 공통 버튼은 화면마다가 아니라 한 번만 눌러 보고, 그 결과는 버튼이 보이는 모든 화면에서 지름길로 씁니다.

- 공통 띠: 위 141px, 아래 196px (화면 3개가 공유, 화면 높이 1848px). 같은 화면 판정에서는 이 영역을 빼고 비교합니다.
- 공통 버튼 **첫째 탭 (상점)**: 4개 화면에서 보임, → 상점
- 공통 버튼 **둘째 탭 (친구)**: 4개 화면에서 보임, → 친구
- 공통 버튼 **넷째 탭 (세 명 사람 아이콘)**: 4개 화면에서 보임, no_change
- 공통 버튼 **다섯째 탭 (활동)**: 4개 화면에서 보임, → 활동
- 공통 버튼 **셋째 탭 (홈)**: 4개 화면에서 보임, → 홈

## Exploration Frontier

- 탐색 커버리지: 10/19 ((화면,행동) 조합 기준, 눌러본 것/발견한 것, 누르지 않고 정리된 것 9개)

### 아직 안 눌러본 프론티어

- 없음 — 발견한 모든 (화면,행동)을 처리했습니다.

### 도달 실패로 포기함(blocked)

- **친구**: 정보 아이콘

### 다시 봐도 후보에 안 나와 정리함(not_visible)

- 없음

### 누르기 전 확대 확인에서 못 찾아 정리함(not_found)

- **상점**: 특별 상품

### 플레이 진입이라 누르지 않음(play_entry)

- **Popup**: 플레이
- **활동**: 플레이

### 게임 밖·광고·뽑기라 누르지 않음(external)

- **친구**: 친구 더 추가

## Genre Map

장르 화면 지도(`knowledge/map_knowledge.json`)와 실제 구조도를 화면 역할 단위로 대 봤습니다. 역할은 조사 모델이 화면마다 고른 값(`screen_role`)이고, common/often/some은 지도에 적은 대략값(측정치 아님)입니다.

- 역할을 붙인 화면 5/5개, 찾은 역할 5개. 앱 시작·홈에서 플레이·결제·광고·게임 밖을 거치지 않고 갈 수 있는 역할 29개 중 5개.

### 찾은 역할

- 홈(`home`), common: 화면 1개, 근거 분류 progression, currency
- 특가·패키지(`offer_popup`), common: 화면 1개, 근거 분류 monetization, currency
- 설명·규칙(`info_popup`), common: 화면 1개, 근거 분류 ui
- 상점(`shop`), common: 화면 1개, 근거 분류 monetization, currency
- 친구(`friends`), often: 화면 1개, 근거 분류 social

### 못 찾은 역할

- common: 로딩(`loading`), 접속 공지·알림(`launch_popup`), 보상 받기(`reward_popup`), 확인창(`confirm_dialog`), 설정(`settings`), 이벤트(`event_hub`), 광고 보상 제안(`rewarded_ad_offer`), 팀·클럽·길드(`team`), 튜토리얼(`tutorial`), 레벨 시작(`level_start`), 생명 부족·충전(`out_of_lives`)
- often: 로그인·약관(`account_gate`), 출석·일일 보상(`daily_reward`), 도움말·고객센터(`help_support`), 프로필(`profile`), 받은편지함(`inbox`), 시즌 패스(`season_pass`), 뽑기·상자·룰렛(`lucky_draw`), 팀 채팅(`team_chat`), 순위표(`leaderboard`), 부스터 설명·구매(`booster_info`)
- some: 꾸미기·건설(`decoration`), 캐릭터 수집·강화(`hero_roster`), 컬렉션·앨범(`collection`)
- 플레이·결제·광고·게임 밖을 거쳐야 갈 수 있음(기본 동작으로는 안 감): 광고 재생(`ad_video`), 플레이(`play`), 일시정지(`pause_menu`), 나가기 확인(`quit_confirm`), 게임 밖(`outside_app`), 이동 수 부족(`out_of_moves`), 레벨 클리어(`level_win`), 레벨 실패(`level_fail`)

### 지도에 없는 전환

역할 사이 전환 중 지도에 없는 것입니다. 역할을 잘못 붙였거나, 게임 밖(에뮬레이터 창 등)으로 나간 흔적이거나, 이 게임만의 구조일 수 있으니 대표 이미지로 확인하세요.

- 상점(`shop`) --(뒤로 화살표 (체크 표시))--> 특가·패키지(`offer_popup`) (`screen_bf3513328b12` → `screen_a6314d2127c8`)
- 친구(`friends`) --(다섯째 탭 (분홍색 체크 마크가 있는 달력 아이콘))--> 특가·패키지(`offer_popup`) (`screen_f2d927c001eb` → `screen_a6314d2127c8`)
- 특가·패키지(`offer_popup`) --(첫째 탭 (가게 간판과 천막 아이콘))--> 상점(`shop`) (`screen_a6314d2127c8` → `screen_bf3513328b12`)

## Screen Types

- **home**: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
  - Evidence: ../../../captures/2026-12-02_09-32-04_520874_survey_raw.png
- **popup**: Candy Crush Soda Saga의 친구 초대 팝업으로, 친구와 함께하면 더 즐거움을 강조하며 친구를 추가하는 옵션이 포함되어 있다.
  - Evidence: ../../../captures/2026-12-02_09-32-45_397228_survey_raw.png
- **shop**: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
  - Evidence: ../../../captures/2026-12-02_09-32-27_167846_survey_raw.png

## Game Elements

이름이 같으면 분류가 달라도 한 항목으로 묶었습니다. 대표 이름은 가장 자주 나온 표기, 대표 분류는 가장 자주 붙은 분류이고, 다른 분류에도 기록됐으면 옆에 적었습니다. 등장 화면은 두 화면 이상일 때만 적습니다.

### monetization
- 가격 표시
- 재화 (골드)
- 주간 할인 섹션
- 특별 상품 버튼

### ui
- Booster Indicator
- Candy Icons
- Event Notification
- Gold Indicator
- Home Button
- Level Stars
- Life Indicator (Hearts)
- Next Level Indicator
- Settings Icon
- Team Button
- 메시지함 버튼
- 별 아이콘
- 보상 설명
- 상단 정보 아이콘
- 상점 버튼
- 알림 아이콘
- 친구 버튼
- 친구 초대 메시지
- 친구 초대 버튼
- 팀 아이콘
- 플레이 버튼 — 2개 화면: Popup, 활동
- 하트 요청 설명
- 활동 타이틀

## Button And Navigation Candidates

### progression
- 친구 더 추가 (confidence=1.00) - 진행을 위한 다음 단계로 리디렉션
- 플레이 (confidence=0.95) - 게임 시작을 위한 버튼이므로 진행 버튼으로 분류.

### risky_monetization
- 구매 (confidence=1.00) - 구매 버튼 포함.

### safe_navigation
- 뒤로 화살표 (체크 표시) (confidence=1.00) - 새 화면 나가기 찾기
- 정보 아이콘 (confidence=1.00) - 새 화면 나가기 찾기

### structure
- 첫째 탭 (분홍 하늘색 사람 두 명 대화 풍선 아이콘) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (분홍 하늘색 사람 두 명 대화 풍선 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (세 명 사람 아이콘) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (달력 아이콘, 분홍색 체크표시) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (말풍선 안에 사람 두 명 아이콘) (confidence=1.00) - 탭바 찾기
- 셋째 탭 (별 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (사람 세 명 아이콘) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (달력 아이콘) (confidence=1.00) - 탭바 찾기
- 주간 할인 (confidence=1.00) - 주간 할인 섹션.
- 특별 상품 (confidence=1.00) - 특별 상품 리스트.
- 작은 스낵! (confidence=1.00) - 작은 스낵 섹션.
- 첫째 탭 (점포 간판 모양 아이콘에 빨간 느낌표 배지 아이콘) (confidence=1.00) - 탭바 찾기
- 셋째 탭 (노란 별 아이콘 위에 녹색 판 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (파란 다이아몬드형 테두리 안 흰 사람 세 명 아이콘) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (분홍색 체크 마크가 있는 달력 아이콘) (confidence=1.00) - 탭바 찾기
- 정보 아이콘 (confidence=1.00) - 상단에 정보 관련 추가 기능으로 확인
- 첫째 탭 (가게 형태 아이콘, 오른쪽 위 빨간색 느낌표 배지) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (말풍선 안에 분홍색과 하늘색 사람 아이콘) (confidence=1.00) - 탭바 찾기
- 셋째 탭 (노란 별 아이콘 위 초록 바닥) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (달력 아이콘, 분홍색 체크 표시) (confidence=1.00) - 탭바 찾기
- 첫째 탭 (가게 간판과 천막 아이콘) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (사람 두 명 말풍선 아이콘) (confidence=1.00) - 탭바 찾기
- 셋째 탭 (노란 별 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (세 사람 모양 다이아몬드 아이콘) (confidence=1.00) - 탭바 찾기

### unknown
- ? (confidence=0.80) - 도움말 또는 추가 정보 버튼.
- 생명 (confidence=0.85) - 현재 생명 상태 표시.
- ₩50 (confidence=0.85) - 재화 상태 표시.

## Evidence Index

화면 타입이 바뀌는 지점만 남겼습니다(같은 화면 연속 관찰은 건수로 표시).

- Step 1: home
  - Image: ../../../captures/2026-12-02_09-32-04_520874_survey_raw.png
  - Summary: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
- Step 2: shop
  - Image: ../../../captures/2026-12-02_09-32-27_167846_survey_raw.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
- Step 3: popup
  - Image: ../../../captures/2026-12-02_09-32-45_397228_survey_raw.png
  - Summary: Candy Crush Soda Saga의 친구 초대 팝업으로, 친구와 함께하면 더 즐거움을 강조하며 친구를 추가하는 옵션이 포함되어 있다.
- Step 4–5 (2건): home
  - Image: navigation/representatives/screen_248f46889195.png
  - Summary: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
- Step 6–8 (3건): popup
  - Image: navigation/representatives/screen_f2d927c001eb.png
  - Summary: Candy Crush Soda Saga의 친구 초대 팝업으로, 친구와 함께하면 더 즐거움을 강조하며 친구를 추가하는 옵션이 포함되어 있다.
- Step 9–15 (7건): shop
  - Image: navigation/representatives/screen_bf3513328b12.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
- Step 16–18 (3건): popup
  - Image: ../../../captures/2026-12-02_09-34-11_950494_survey_raw.png
  - Summary: Candy Crush Soda Saga의 활동 알림 팝업으로, 게임에 참여하여 보상을 받을 수 있는 옵션을 설명하고 있다.
- Step 19: shop
  - Image: navigation/representatives/screen_bf3513328b12.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
- Step 20: home
  - Image: navigation/representatives/screen_248f46889195.png
  - Summary: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
- Step 21: shop
  - Image: navigation/representatives/screen_bf3513328b12.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
- Step 22: home
  - Image: navigation/representatives/screen_248f46889195.png
  - Summary: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
- Step 23: shop
  - Image: navigation/representatives/screen_bf3513328b12.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
- Step 24: home
  - Image: navigation/representatives/screen_248f46889195.png
  - Summary: Candy Crush Soda Saga의 홈 화면으로, 레벨 진행 상태, 생명 및 재화 표시가 포함되어 있다.
- Step 25–28 (4건): popup
  - Image: navigation/representatives/screen_f2d927c001eb.png
  - Summary: Candy Crush Soda Saga의 친구 초대 팝업으로, 친구와 함께하면 더 즐거움을 강조하며 친구를 추가하는 옵션이 포함되어 있다.
- Step 29–34 (6건): shop
  - Image: navigation/representatives/screen_bf3513328b12.png
  - Summary: Candy Crush Soda Saga의 상점 화면으로, 재화를 사용하여 아이템을 구매할 수 있는 옵션이 포함되어 있다.
