# Game Structure Survey

이 문서는 `game_survey.jsonl`의 화면 캡처와 구조화된 조사 기록으로 생성되었습니다.

## Overview

- Game: Candy Crush Soda Saga (장르: 매치3 퍼즐)
- Survey records: 10
- Unique screen signatures: 4
- Navigation nodes: 4 (화면 타입별: home 1, popup 2, shop 1)

## Game Structure Diagram

Autodrive가 관찰한 실제 화면 전환입니다. 실선은 루트에서 BFS로 만든 계층(트리), 점선은 트리에 들어가지 않은 교차 링크입니다.

```mermaid
flowchart LR
    screen_screen_dfb5ab45468b["홈"]
    screen_screen_9843800adadc["상점"]
    screen_screen_05edc17450ec["Popup(1)"]
    screen_screen_29344fc062d0["Popup(2)"]
    screen_screen_dfb5ab45468b -->|"첫째 탭 (상점)"| screen_screen_9843800adadc
    screen_screen_9843800adadc -->|"둘째 탭 (분홍색과 하늘색 사람 두 명 대화말 아이콘)"| screen_screen_05edc17450ec
    screen_screen_05edc17450ec -->|"정보 아이콘"| screen_screen_29344fc062d0
    screen_screen_05edc17450ec -.->|"i 아이콘"| screen_screen_29344fc062d0
    screen_screen_29344fc062d0 -.->|"닫기"| screen_screen_05edc17450ec
```

연결선은 실제 전환, `survey only`는 조사 기록에만 있는 화면입니다.

## Screen Hierarchy

루트에서 BFS로 투영한 화면 계층입니다.

- **홈** (`home`, visits=1)
  - Evidence: navigation/representatives/screen_dfb5ab45468b.png
  - **상점** (`shop`, visits=1) — via '첫째 탭 (상점)'
    - Evidence: navigation/representatives/screen_9843800adadc.png
    - **Popup(1)** (`popup`, visits=6) — via '둘째 탭 (분홍색과 하늘색 사람 두 명 대화말 아이콘)'
      - Evidence: navigation/representatives/screen_05edc17450ec.png
      - **Popup(2)** (`popup`, visits=2) — via '정보 아이콘'
        - Evidence: navigation/representatives/screen_29344fc062d0.png

### Cross Links (트리 밖 간선)

- **Popup(1)** (`popup`, visits=6) --(i 아이콘)--> **Popup(2)** (`popup`, visits=2)
- **Popup(2)** (`popup`, visits=2) --(닫기)--> **Popup(1)** (`popup`, visits=6)

## Persistent UI

여러 화면에 같은 모습·같은 자리로 보이는 UI입니다. 공통 버튼은 화면마다가 아니라 한 번만 눌러 보고, 그 결과는 버튼이 보이는 모든 화면에서 지름길로 씁니다.

- 공통 띠: 위 0px, 아래 196px (화면 3개가 공유, 화면 높이 1848px). 같은 화면 판정에서는 이 영역을 빼고 비교합니다.
- 공통 버튼 **둘째 탭 (분홍색과 하늘색 사람 두 명 대화말 아이콘)**: 2개 화면에서 보임, → Popup(1)
- 공통 버튼 **넷째 탭 (사람 세 명 아이콘, 다이아몬드 모양 배경)**: 2개 화면에서 보임, 아직 안 눌러 봄
- 공통 버튼 **다섯째 탭 (달력 아이콘, 분홍색 체크 표시)**: 2개 화면에서 보임, 아직 안 눌러 봄

## Exploration Frontier

- 탐색 커버리지: 4/13 ((화면,행동) 조합 기준, 눌러본 것/발견한 것, 누르지 않고 정리된 것 5개)

### 아직 안 눌러본 프론티어

- **공통 버튼(네비게이션 바)**: 넷째 탭 (분홍색과 하얀색 사람 두 명 다이아몬드형 배경 아이콘), 다섯째 탭 (달력에 분홍 체크 아이콘)
- **상점**: 뒤로 화살표 아이콘, 셋째 탭 (홈)

### 도달 실패로 포기함(blocked)

- 없음

### 다시 봐도 후보에 안 나와 정리함(not_visible)

- 없음

### 누르기 전 확대 확인에서 못 찾아 정리함(not_found)

- **Popup(1)**: 메시지함 아이콘

### 플레이 진입이라 누르지 않음(play_entry)

- 없음

### 게임 밖·광고·뽑기라 누르지 않음(external)

- **Popup(1)**: 친구 더 추가

## Genre Map

장르 화면 지도(`knowledge/map_knowledge.json`)와 실제 구조도를 화면 역할 단위로 대 봤습니다. 역할은 조사 모델이 화면마다 고른 값(`screen_role`)이고, common/often/some은 지도에 적은 대략값(측정치 아님)입니다.

- 역할을 붙인 화면 4/4개, 찾은 역할 4개. 앱 시작·홈에서 플레이·결제·광고·게임 밖을 거치지 않고 갈 수 있는 역할 29개 중 4개.

### 찾은 역할

- 홈(`home`), common: 화면 1개, 근거 분류 progression, currency
- 설명·규칙(`info_popup`), common: 화면 1개, 근거 분류 ui
- 상점(`shop`), common: 화면 1개, 근거 분류 monetization, currency
- 친구(`friends`), often: 화면 1개, 근거 분류 social

### 못 찾은 역할

- common: 로딩(`loading`), 접속 공지·알림(`launch_popup`), 특가·패키지(`offer_popup`), 보상 받기(`reward_popup`), 확인창(`confirm_dialog`), 설정(`settings`), 이벤트(`event_hub`), 광고 보상 제안(`rewarded_ad_offer`), 팀·클럽·길드(`team`), 튜토리얼(`tutorial`), 레벨 시작(`level_start`), 생명 부족·충전(`out_of_lives`)
- often: 로그인·약관(`account_gate`), 출석·일일 보상(`daily_reward`), 도움말·고객센터(`help_support`), 프로필(`profile`), 받은편지함(`inbox`), 시즌 패스(`season_pass`), 뽑기·상자·룰렛(`lucky_draw`), 팀 채팅(`team_chat`), 순위표(`leaderboard`), 부스터 설명·구매(`booster_info`)
- some: 꾸미기·건설(`decoration`), 캐릭터 수집·강화(`hero_roster`), 컬렉션·앨범(`collection`)
- 플레이·결제·광고·게임 밖을 거쳐야 갈 수 있음(기본 동작으로는 안 감): 광고 재생(`ad_video`), 플레이(`play`), 일시정지(`pause_menu`), 나가기 확인(`quit_confirm`), 게임 밖(`outside_app`), 이동 수 부족(`out_of_moves`), 레벨 클리어(`level_win`), 레벨 실패(`level_fail`)

### 지도에 없는 전환

역할 사이 전환 중 지도에 없는 것입니다. 역할을 잘못 붙였거나, 게임 밖(에뮬레이터 창 등)으로 나간 흔적이거나, 이 게임만의 구조일 수 있으니 대표 이미지로 확인하세요.

- 없음

## Screen Types

- **home**: 게임의 중심 화면으로, 보드 정보와 네비게이션이 포함되어 있음.
  - Evidence: ../../../captures/2026-12-02_07-47-06_210941_survey_raw.png
- **popup**: 친구 추가 및 메시징 기능에 대한 안내 팝업입니다.
  - Evidence: ../../../captures/2026-12-02_07-47-38_529541_survey_raw.png
- **shop**: 게임 내 아이템을 구매하는 화면으로 재화와 상품 정보가 포함되어 있음.
  - Evidence: ../../../captures/2026-12-02_07-47-24_966236_survey_raw.png

## Game Elements

이름이 같으면 분류가 달라도 한 항목으로 묶었습니다. 대표 이름은 가장 자주 나온 표기, 대표 분류는 가장 자주 붙은 분류이고, 다른 분류에도 기록됐으면 옆에 적었습니다. 등장 화면은 두 화면 이상일 때만 적습니다.

### monetization
- Gold
- Gold Offers
- Snacks
- Special Items
- Weekly Discount

### ui
- X 아이콘
- 메시지함 탭
- 목표 점수
- 이동 수
- 재화
- 정보 아이콘
- 친구 더 추가 버튼
- 친구 탭
- 하트
- 현재 레벨
- 확인 버튼

## Button And Navigation Candidates

### progression
- 친구 더 추가 (confidence=0.80) - 친구를 추가하기 위한 진행 버튼입니다.
- 확인 (confidence=0.95) - 확인 버튼으로 다음 화면으로 진행하는 기능

### risky_monetization
- ₩5,500 (confidence=0.80) - 상품 구매를 위한 가격 표시
- 이벤트 혜택 (confidence=0.80) - 이벤트 관련 상품명
- 10 (confidence=0.80) - 재화의 수량 표시
- 30 (confidence=0.80) - 재화의 수량 표시
- 60 (confidence=0.80) - 재화의 수량 표시

### safe_navigation
- 뒤로 화살표 아이콘 (confidence=1.00) - 새 화면 나가기 찾기
- 정보 아이콘 (confidence=1.00) - 새 화면 나가기 찾기
- 닫기 (confidence=0.90) - 팝업을 닫기 위한 아이콘입니다.
- 친구 아이콘 (confidence=0.80) - 네비게이션 바의 친구 아이콘입니다.
- 메시지함 아이콘 (confidence=0.80) - 네비게이션 바의 메시지함 아이콘입니다.

### structure
- 첫째 탭 (작은 가게 처럼 생긴 입구 아이콘, 오른쪽 위에 빨간 느낌표) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (말풍선 안에 사람 두 명 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (사람 세 명 아이콘, 다이아몬드 모양 배경) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (달력 아이콘, 분홍색 체크 표시) (confidence=1.00) - 탭바 찾기
- 둘째 탭 (분홍색과 하늘색 사람 두 명 대화말 아이콘) (confidence=1.00) - 탭바 찾기
- 셋째 탭 (노란 별 아이콘) (confidence=1.00) - 탭바 찾기
- 넷째 탭 (분홍색과 하얀색 사람 두 명 다이아몬드형 배경 아이콘) (confidence=1.00) - 탭바 찾기
- 다섯째 탭 (달력에 분홍 체크 아이콘) (confidence=1.00) - 탭바 찾기

## Evidence Index

화면 타입이 바뀌는 지점만 남겼습니다(같은 화면 연속 관찰은 건수로 표시).

- Step 1: home
  - Image: ../../../captures/2026-12-02_07-47-06_210941_survey_raw.png
  - Summary: 게임의 중심 화면으로, 보드 정보와 네비게이션이 포함되어 있음.
- Step 2: shop
  - Image: ../../../captures/2026-12-02_07-47-24_966236_survey_raw.png
  - Summary: 게임 내 아이템을 구매하는 화면으로 재화와 상품 정보가 포함되어 있음.
- Step 3–10 (8건): popup
  - Image: ../../../captures/2026-12-02_07-47-38_529541_survey_raw.png
  - Summary: 친구 추가 및 메시징 기능에 대한 안내 팝업입니다.
