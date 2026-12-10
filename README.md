# ESP32-CAM heat meter

KHM-CM20의 상단 5자리와 하단 3자리를 읽어 **상단 × 1000 + 하단 = 누적 kWh**로 기록합니다.
예: `00000 / 301` = 301 kWh = 0.301 MWh. `00000 / 999` 다음은 `00001 / 000`입니다.

## 구성

집 HA OS 앱 → ESP32-CAM 조명 촬영 → 로컬 7세그먼트 또는 Gemini OCR → 3회 일치 및 증가량 검사 → MQTT → HA 센서.
기본 주기는 3600초이며 앱 시작 때 첫 판독을 실행하고 이후 같은 간격으로 반복합니다.
회사 PC는 최종 운영에 필요하지 않습니다. 기본 `ocr_backend=local`은 사진을 외부로 전송하지 않습니다. `gemini`를 선택하면 지정한 LCD 영역만 Google API에 전송합니다.
회사와 집 사이를 연결하거나 카메라 포트를 인터넷에 공개할 필요도 없습니다.

### 촬영 및 LCD 영역 크롭 예시

| ESP32-CAM 촬영 · LCD 영역 지정 | OCR에 전달하는 LCD 크롭 |
| --- | --- |
| ![계량기 촬영 화면과 초록색 LCD 선택 영역](docs/images/meter-capture.png) | ![선택한 LCD 영역을 잘라낸 OCR 입력 이미지](docs/images/meter-lcd-crop.png) |

촬영 화면의 초록색 사각형으로 LCD 영역을 지정합니다. Gemini 방식에서는 이 영역만 잘라 API에 전송합니다. 위 예시는 상단 `00000`, 하단 `524`로 **524 kWh (0.524 MWh)**입니다.

**판독 결과**

```json
{
  "status": "정상 기록",
  "last": {
    "kwh": 524,
    "mwh": "0.524",
    "upper": "00000",
    "lower": "524",
    "read_at": "2026-12-10T06:06:34.401929+00:00"
  },
  "enabled": true,
  "calibration": null,
  "ocr_backend": "gemini",
  "cloud_crop": {
    "image_size": [
      800,
      600
    ],
    "rect": [
      0.23684210526315788,
      0.47539747807017546,
      0.8092105263157895,
      0.8679413377192983
    ]
  }
}
```

0.2.0 Gemini 업데이트·키 입력·영역 선택은 [GEMINI-UPDATE.md](GEMINI-UPDATE.md)를 참고하세요. 아래 32점 보정 절차는 기존 로컬 방식입니다.

## 프로젝트 구성

- `heat_meter/`: HA OS 로컬 앱. 컨테이너, 보정 화면, 촬영, OCR, MQTT 포함.
- `firmware/CameraWebServer/`: 기존 Arduino 소스를 복사하여 Wi-Fi 전환·재연결·800×600 기본 해상도 적용.
- `firmware/CameraWebServer/WiFiSecrets.h`: 직접 생성하는 **로컬 전용 인증정보 파일**. Git과 배포 ZIP에서 제외합니다.
- `examples/reference-calibration.json`: 샘플로 사용한 휴대폰 사진(3072×4096)에만 맞는 숫자 좌표. 실제 카메라에는 그대로 적용하지 마세요.
- `examples/options.company.json`: 자동 기록이 꺼진 PC 시험용 설정.
- `capture.py`: 기존 예제의 단일 촬영 도구.
- `tests/`: 사진 판독, 0~9 패턴, 밝기 변화, 자리올림, 이상값, LED 복원, MQTT 통신 및 웹 API 시험.

## Arduino 펌웨어 설치

1. `firmware/CameraWebServer/WiFiSecrets.example.h`를 같은 폴더의 `WiFiSecrets.h`로 복사한 다음 Arduino IDE에서 `CameraWebServer.ino`를 엽니다.
2. `WiFiSecrets.h` 탭의 `HOME_SSID`, `HOME_PASSWORD`에 집의 2.4 GHz Wi-Fi 정보를 입력하고 저장합니다. 채팅에 비밀번호를 보내지 않아도 됩니다.
3. 보드는 **AI Thinker ESP32-CAM**, 기존에 사용한 업로드 포트를 선택합니다.
4. 업로드 후 회사에서 웹 화면이 다시 열리는지 확인합니다. 시리얼 모니터 속도는 115200입니다.
5. 해상도 기본값은 SVGA(800×600)입니다. 집에서 변경했다면 최종 해상도를 펌웨어에도 반영하고 다시 보정하세요.

2026-12-07 수정본 v2는 AI Thinker 모델에서 센서별 기본 방향 보정이 끝난 뒤 `vflip`과 `hmirror`의 현재 값을 각각 뒤집어 180도 회전합니다. 두 값을 무조건 1로 설정하지 않습니다. 원본 예제에서 OV3660은 이미 `vflip=1`로 보정하므로, 기본 `hmirror=0`인 경우 회전 후에는 `vflip=0`, `hmirror=1`이 됩니다. 재부팅에도 적용되며 JPEG 촬영과 스트리밍 모두 같은 방향입니다. 업로드 전 OCR 자동 기록을 끄고(`enabled=false`) 업로드 후 새 사진으로 숫자 좌표를 다시 지정하세요. 기존 좌표는 해상도가 같아도 회전된 사진에는 맞지 않습니다. 웹 설정만 바꾸는 것은 펌웨어의 기본값 변경을 대신하지 않습니다.

Wi-Fi는 등록된 두 네트워크 중 접속 가능한 곳에 연결합니다. 집에서 IP는 달라질 수 있습니다.
ZIP을 다른 PC에서 풀었다면 `WiFiSecrets.example.h`를 `WiFiSecrets.h`로 복사하고 직접 입력해야 합니다.
컴파일된 펌웨어에도 Wi-Fi 비밀번호가 포함되므로 빌드 산출물은 ZIP에 넣지 않습니다.

## 로컬 실행 및 테스트

Python 3.12 이상에서 프로젝트 루트를 기준으로 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r heat_meter\requirements.txt
.\.venv\Scripts\python heat_meter\ocr.py path/to/reference-photo.jpg examples\reference-calibration.json
.\.venv\Scripts\python -m unittest discover -s tests -v
```

사진의 예상 출력은 `upper=00000`, `lower=301`, `kwh=301`입니다.
사진 원본은 배포물에 포함하지 않습니다. 다른 PC에서는 개인 사진 회귀 테스트 하나가 건너뛰어집니다.

실제 카메라로 보정 화면을 시험하려면:

```powershell
.\.venv\Scripts\python heat_meter\app.py --options examples\options.company.json --data runtime --bind 127.0.0.1
```

브라우저에서 `http://127.0.0.1:8099`를 열어 **LED 시험 촬영**을 누릅니다.
PC 시험 설정은 `enabled=false`이므로 MQTT 전송은 실행하지 않습니다.
카메라 영상 스트리밍은 닫고 시험하세요. LED는 각 촬영 시 켜지며 이후 원래 밝기 설정으로 복원됩니다.

## HA OS 설치

1. 카메라를 집 Wi-Fi에 연결하고 공유기에서 IP를 확인합니다. DHCP 예약으로 IP를 고정하는 편이 좋습니다.
2. LCD 전체가 보이도록 카메라를 고정합니다. 숫자 높이는 최소 16픽셀, 가능하면 25픽셀 이상을 확보합니다. 아래쪽 작은 숫자가 기준입니다.
3. LED 반사가 숫자를 덮지 않도록 위치·각도·밝기를 조정합니다. 기본 밝기는 32/255입니다. 상시 점등은 필요하지 않습니다.
4. HA OS에 Mosquitto broker 앱을 설치하고 MQTT 통합을 연결합니다. 앱에서 사용할 계정·비밀번호를 준비합니다.
5. Samba share 등으로 HA의 **addons 공유 폴더**에 이 프로젝트의 `heat_meter` 폴더 전체를 복사합니다. HA 내부 경로는 `/addons/heat_meter/config.yaml`이 되어야 합니다. `custom_components` 폴더에 넣는 방식이 아닙니다.
6. 앱 스토어(구 버전에서는 애드온 스토어)에서 업데이트 확인을 실행하면 **Local apps / Local add-ons**에 **Heat Meter Camera OCR**이 표시됩니다. 설치합니다. 최초 설치에는 컨테이너 이미지·Python 패키지 다운로드가 필요합니다.
7. 앱 설정에서 `camera_url`을 집 카메라 주소로, MQTT 접속 정보를 집 환경에 맞게 바꿉니다. `enabled`는 아직 끕니다.
8. 앱 시작 → 웹 UI 열기 → LED 시험 촬영.
9. 상단 왼쪽부터 5자리, 하단 왼쪽부터 3자리 순서로 각 숫자의 네 모서리를 지정합니다. 순서는 **왼쪽 위 → 오른쪽 위 → 오른쪽 아래 → 왼쪽 아래**입니다. 숫자 `1`도 `8`이 표시될 전체 자리 폭을 잡아야 합니다.
10. 보정 저장 및 판독 시험을 실행합니다. 각 노란 표식이 7개 선의 가운데에 놓여야 합니다. 실패 시 해당 자리의 네 점을 조정합니다. 반복 촬영 결과가 눈으로 읽은 값과 일치하는지 확인합니다.
11. 앱 설정의 `initial_kwh`에 **현재 실제 누적 kWh**를 입력합니다. 과거 사진의 301을 그대로 쓰지 마세요. `enabled=true`로 바꾸고 앱을 재시작합니다.
12. HA의 MQTT 장치 아래 누적 열사용량, 마지막 정상 판독, 판독 상태 센서가 생성되는지 확인합니다. 최소 두 번의 실제 판독을 검증합니다.

## 기록과 오류 정책

- 첫 기록은 사용자가 입력한 현재 계량값과 비교합니다. 이후 마지막 허용값을 `/data/state.json`에 저장하여 재시작에도 감소 검사를 유지합니다.
- 세 장 모두 같은 값이어야 기록합니다. 두 장만 맞아도 채택하지 않습니다.
- 누적 감소는 계량기 초기화로 간주하지 않고 거부합니다. 따라서 OCR 오인식 때문에 HA가 사용량을 크게 더하는 것을 방지합니다.
- 시간당 최대 증가 기본값은 30 kWh이며 계량값 반올림·양자화를 위해 2 kWh 여유를 둡니다. 한 번의 증가 한도는 100 kWh입니다. 이는 계량기 사양에서 도출한 값이 아니라 조정 가능한 초기 기준입니다.
- 오래 중단되어 실제 증가량이 한도를 넘으면 기록이 거부됩니다. 실제 수치를 확인한 후 한도를 조정하세요.
- 최초 값과 맞지 않는 경우, MQTT 전송 실패, 저대비, 모호한 선, 해상도 변경은 0으로 대체하지 않습니다. 실패한 주기는 건너뛰며 다음 주기에 재시도합니다.
- MQTT discovery는 retained, 판독값은 non-retained입니다. HA 재시작 후에는 다음 정상 판독까지 기다릴 수 있습니다. 새 판독 없이 약 2시간 2분이 지나면 수치 센서를 unavailable로 처리합니다.
- 매 판독의 시간과 원시 숫자 두 줄을 MQTT 속성으로 보냅니다. 상태 센서의 `ok/error`와 마지막 정상 판독 시각을 함께 확인하세요.
- 저장하는 사진은 최근 촬영 한 장과 마지막 정상 판독 한 장뿐입니다. 무제한 사진 로그를 만들지 않습니다.
- 보정값과 상태는 앱 전용 `/data`에 있습니다. 앱 업데이트·재시작에는 유지되며 앱 삭제 시 사라질 수 있습니다. HA 백업에 앱 데이터를 포함하세요.
- `initial_kwh`를 바꿔도 이미 저장된 기준값을 덮어쓰지 않습니다. 계량기 교체·수동 정정 시에는 자동 기록을 끄고 저장된 기준값 및 HA 통계를 함께 검토해야 합니다.

## HA에서 일별·월별 사용량

생성된 누적 kWh 센서를 입력으로 HA의 Utility Meter(유틸리티 미터) 도우미를 만들고 주기를 일/월로 선택합니다.
누적 센서 자체의 `device_class`는 `energy`, `state_class`는 `total_increasing`입니다.
열사용량을 전력 사용량과 혼동해 전력 총계에 합산하지 마세요.

## 검증 범위

2026-12-02 검증: AI Thinker ESP32-CAM / Arduino ESP32 core 3.3.12 컴파일 성공(프로그램 1,160,737 bytes, 정적 RAM 70,568 bytes). 해당 컴파일 기록은 이 프로젝트 개발 당시의 환경 기준입니다.
Linux amd64 컨테이너 빌드 및 웹 서비스 시작 성공. 사진 회귀를 포함한 11개 테스트 통과.
Windows 네이티브 루프백 테스트에서는 간헐적인 WinError 10054가 관찰되었습니다. 최종 통합 검증은 운영 대상에 가까운 Linux 컨테이너에서 수행했습니다.

제공 사진으로 301 kWh 판독 및 밝기 변화 검증, 합성 0~9 패턴, 오류 처리, 실제 paho 클라이언트와 로컬 MQTT 프로토콜 시험을 수행합니다.
사진 한 장에 맞춘 OCR이므로 모든 실제 숫자·조명·LCD 잔상에서의 정확도를 보장하지 않습니다. 카메라가 움직여도 해상도가 같으면 자동으로 이동을 감지하지 못합니다. 단단히 고정하고 이동 시 재보정하세요.
각 설치 환경에서 Mosquitto 인증, 조명, 초점 및 장기간 판독 안정성을 별도로 확인하세요.

공식 자료:
- https://contributors.home-assistant.io/apps/first-app/
- https://contributors.home-assistant.io/apps/reference/configuration/
- https://www.home-assistant.io/integrations/sensor.mqtt/
- https://github.com/espressif/arduino-esp32/tree/master/libraries/ESP32/examples/Camera/CameraWebServer

## 대시보드 예제

`dashboards/assets/heat-meter-comic.png`를 HA의 `/config/www/heat-meter-comic.png`로 복사하고 `dashboards/heat-meter-comic-card.yaml`의 센서 ID를 자신의 엔티티로 변경하세요. 이 파일은 계량기 그림 카드 예제입니다. 운영 환경에서 UI로 구성한 요금 대시보드와 도우미 전체의 백업은 포함하지 않습니다.

## 공개 저장소와 개인정보

Wi-Fi 인증정보, Gemini API 키, MQTT 비밀번호, 운영 중 자동 촬영 사진, 운영 데이터, 빌드 결과는 커밋하지 않습니다. `docs/images/`에는 공개용으로 제공한 촬영·크롭 예시 두 장만 포함합니다. 실제 인증정보는 로컬 `WiFiSecrets.h`와 HA 앱 설정에 입력하세요. Gemini 모델 이름은 계정에서 사용 가능한 이미지 입력 지원 모델로 설정해야 하며, API 비용은 구독 요금과 별개일 수 있습니다.

## 기여자 · Contributors

- [realmadkid](https://github.com/realmadkid): 프로젝트 기획, 하드웨어 설치, 실제 계량기 검증 및 운영.
- OpenAI Codex (AI 개발 보조): 펌웨어·OCR·Home Assistant 연동 구현 지원, 테스트, 문서화 및 대시보드 구성 지원.

## 출처 및 원본 프로젝트

펌웨어는 Espressif Arduino ESP32의 CameraWebServer 예제를 기반으로 수정했습니다. 원본 파일의 저작권 및 라이선스 표기를 유지합니다. 그림은 AI로 생성한 프로젝트용 이미지입니다.

### 공개 준비 시 재검증 (2026-12-10)

Windows / Python 3.13: 17개 테스트 중 15개 통과, 개인 사진 회귀 1개 건너뜀. HTTP 보정 차단 응답 테스트 1개는 `ConnectionResetError (WinError 10054)`로 실패했습니다. 전체 통과로 간주하지 않으며 Linux 컨테이너에서 재검증이 필요합니다. Gemini 테스트는 모의 API 응답을 사용하며 실제 유료 API를 호출하지 않습니다.
