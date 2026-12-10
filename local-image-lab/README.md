# Local Image Lab

독립 실행형 Windows 이미지 생성 프로그램. 기존 Local AI Studio의 소스·설정·데이터와 분리된 하위 프로젝트입니다.

## 기능
- stable-diffusion.cpp 기반 로컬 이미지 생성
- 입력 이미지를 바탕으로 프롬프트 기반 수정(img2img)
- 로컬 이미지 라이브러리
- 해상도, 스텝, CFG, 시드 및 수정 강도 설정
- Vulkan 우선 실행, CPU 대체 엔진

## 실행
Python 3.12 환경에서 `pip install -r requirements.txt` 후 `python app.py`.

모델 파일은 `data/models`에 직접 추가합니다. 생성 결과는 `data/library`에 저장됩니다. 모델은 크기와 라이선스가 제각각이므로 실행 패키지에 포함하지 않으며, 최초 모델 준비에는 인터넷이 필요합니다.

## 성능 참고
GPU 가속은 stable-diffusion.cpp Vulkan 백엔드가 지원하는 GPU에서 사용됩니다. 실제 속도와 가능한 해상도는 GPU, VRAM, 모델에 따라 달라집니다. 이 앱은 생성 작업을 별도 스레드와 프로세스로 실행하고 취소 기능을 제공합니다.
