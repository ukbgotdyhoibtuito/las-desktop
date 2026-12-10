# Local Image Lab

독립 실행형 Windows 이미지 생성 프로그램. 기존 Local AI Studio의 소스·설정·데이터와 분리된 하위 프로젝트입니다.

## 첫 실행
배포 ZIP에 이미지 생성 엔진과 기본 이미지 모델이 함께 포함됩니다. 압축을 풀고 `Local Image Lab.exe`를 실행하면 됩니다. Python, 별도 엔진 설치, 모델 파일 수동 다운로드가 필요하지 않습니다.

## 기본 모델
- SDXL Base 1.0 (FP16 safetensors 체크포인트)
- 기본 모델 파일은 `data/models/sd_xl_base_1.0.safetensors`에 포함됩니다.
- 모델 라이선스와 모델 카드는 `data/models` 안에 함께 제공됩니다.
- 기본 모델은 약 6.94 GB이므로 배포 ZIP도 대용량입니다.

## 기능
- 로컬 이미지 생성 및 프롬프트 기반 이미지 수정(img2img)
- 생성 이미지 라이브러리
- 해상도, 스텝, CFG, 시드 및 수정 강도 설정
- Vulkan 우선 실행, CPU 대체 엔진
- 생성 취소 및 앱 내부 데이터 저장

## 성능 참고
GPU 가속은 stable-diffusion.cpp Vulkan 백엔드가 지원하는 GPU에서 사용됩니다. 실제 속도와 가능한 해상도는 GPU, VRAM, 시스템 메모리에 따라 달라집니다. GPU 메모리가 부족하거나 호환되지 않는 PC에서는 생성이 느려지거나 실행되지 않을 수 있습니다. 모든 PC에서 동일한 속도를 보장하지 않습니다.

## 데이터 위치
모델과 생성 결과는 앱 폴더 내부의 `data/models`, `data/library`에 저장됩니다. 앱 폴더를 통째로 이동해도 데이터가 함께 이동하도록 구성합니다.

## 모델 라이선스
SDXL Base 1.0은 Stability AI의 CreativeML Open RAIL++-M 라이선스가 적용됩니다. 동봉된 `SDXL-LICENSE.md`와 `SDXL-MODEL-CARD.md`를 확인하세요. 모델을 사용하는 사람은 해당 라이선스의 사용 제한과 의무를 따라야 합니다.
