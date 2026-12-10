# Heat Meter Camera OCR 0.2.0 업데이트

## 기존 HA 앱 업데이트

1. 현재 앱 구성에서 `enabled=false`를 저장하고 앱을 중지합니다. HA 백업에 이 앱 데이터를 포함합니다.
2. ZIP의 `heat_meter` 폴더 내용을 기존 `/addons/heat_meter/`에 덮어씁니다. `/addons/heat_meter/heat_meter/`처럼 중첩되지 않게 합니다.
3. 앱 스토어 메뉴에서 업데이트 확인 후 Heat Meter Camera OCR의 **0.2.0 업데이트**를 실행합니다. 기존 앱을 삭제하지 마세요. 기준값과 보정은 앱 전용 `/data`에 있습니다.
4. 구성에 아래 항목을 설정하고 저장·재시작합니다. 기존 카메라와 MQTT 설정을 유지합니다.

```yaml
ocr_backend: gemini
gemini_api_key: "여기에 복사한 키를 직접 입력"
gemini_model: gemini-4-hydrogen
enabled: false
interval_seconds: 3600
```

5. 웹 UI에서 **LED 시험 촬영 → LCD 왼쪽 위·오른쪽 아래 선택 → LCD 영역 저장 → Gemini 시험 판독** 순서로 진행합니다.
6. 새로 촬영하면서 여러 차례 실제 LCD와 대조한 후 `enabled=true`로 저장·재시작합니다. 최초 기록일 때만 `initial_kwh`가 기준으로 사용됩니다. 기존 기록이 있으면 저장된 값이 계속 기준입니다.

시험은 API를 1회 호출하지만 HA에 기록하지 않습니다. 자동 기록은 한 주기 최대 3회, 세 값이 모두 일치하고 증가량 검사까지 통과해야 전송합니다. 기본 1시간 주기라면 30일 최대 2,160회와 수동 시험 비용이 발생합니다.

사진 해상도·카메라 위치를 바꾸면 LCD 영역을 다시 지정하세요. 403 오류는 키 권한·결제 상태, 404는 모델 이름, 429는 사용 한도·잔액을 확인합니다. 오류 응답이나 실패한 판독을 0으로 기록하지 않습니다.

이 패키지는 HA 앱만 포함합니다. ESP32-CAM 펌웨어를 다시 업로드할 필요가 없습니다. 실제 API 호출은 사용자 키 입력 후에 검증합니다.

공식 API 근거: [이미지 입력](https://aistudio.google.com/docs/image-understanding), [구조화 응답](https://aistudio.google.com/docs/structured-output), [Interactions API](https://aistudio.google.com/docs/interactions-overview).
