# Local Image Lab

Windows용 독립 실행형 로컬 이미지 생성 프로그램입니다. 기존 Local AI Studio의 앱 코드와 사용자 데이터는 사용하지 않습니다.

## 배포 파일

친구에게 전달할 파일은 **하나**입니다.

GitHub Actions의 성공한 빌드에서 `Local-Image-Lab-Windows-Complete` 아티팩트 하나만 내려받아 압축을 한 번 해제하면 됩니다. 압축을 푼 폴더 안의 `Local Image Lab.exe`를 실행합니다. 앱, 실행 엔진, SDXL, Qwen-Image-2512 및 Qwen 보조 모델이 같은 폴더에 모두 포함됩니다.

Python 설치, 별도 이미지 생성 엔진 설치, 모델 파일별 다운로드 또는 여러 ZIP을 합치는 작업은 필요하지 않습니다. 이 Actions 다운로드는 빌드 완료 후 14일 동안 제공됩니다.

## 포함 모델

- **SDXL Base 1.0** — 약 6.94 GB. 기본 이미지 생성 및 현재 구현된 참조 이미지 기반 수정 기능에 사용합니다.
- **Qwen-Image-2512 Q3_K_M** — 약 9.01 GB. 복잡한 프롬프트와 텍스트 표현에 초점을 둔 GGUF 양자화 모델입니다. 원본 BF16 전체 가중치와 동일한 품질을 보장하지 않습니다.
- **Qwen2.5-VL-7B-Instruct Q4_K_M** — 약 4.68 GB. Qwen 이미지 생성용 텍스트 인코더.
- **Qwen Image VAE** — 약 0.25 GB.

전체 모델 파일은 약 21 GB입니다. 최종 다운로드는 실행 파일과 엔진을 포함하므로 더 커질 수 있습니다.

## 기능 및 성능

- 완전 로컬 이미지 생성. 생성 중 외부 서버나 유료 API를 호출하지 않습니다.
- SDXL과 Qwen 모델 선택
- 프롬프트 및 네거티브 프롬프트(SDXL)
- 생성 이미지 라이브러리, 미리보기, 저장
- 참조 이미지 수정(SDXL)
- PC의 RAM, GPU 및 가능한 경우 VRAM 감지
- 모델별 해상도·스텝 자동 설정과 저사양 경고
- 생성 취소 및 앱 폴더 내부 데이터 저장

하드웨어 자동 설정은 메모리 부족 가능성을 낮추는 보수적인 프리셋입니다. 모든 PC에서 일정한 생성 속도를 보장하지는 않습니다. Qwen-Image-2512는 큰 모델이며, 메모리가 부족한 PC에서는 CPU 오프로딩을 사용해도 매우 느릴 수 있습니다.

## 데이터 위치

모델은 `data/models`, 생성 결과는 `data/library`에 저장됩니다. 앱 폴더를 통째로 삭제하면 이 앱의 모델과 생성 결과도 함께 삭제됩니다. Windows 임시 파일이나 운영체제 자체 기록까지 제거한다고 보장하지는 않습니다.

## 라이선스 및 출처

- SDXL Base 1.0: Stability AI의 CreativeML Open RAIL++-M 라이선스. `data/models/SDXL-LICENSE.md`와 모델 카드를 확인하세요.
- Qwen-Image-2512: 모델 카드에 표시된 Apache-2.0. Q3_K_M GGUF는 Unsloth의 양자화 배포본입니다.
- Qwen2.5-VL-7B-Instruct GGUF: Apache-2.0으로 표시된 ggml-org 배포본.
- Qwen Image VAE: Comfy-Org의 Qwen Image 구성요소.

각 모델의 출처·라이선스 및 사용 제한은 배포물 안의 동봉 문서를 확인하세요.
