App-owned Ollama runtime location

Place the complete Windows Ollama runtime distribution in this directory.
The app expects runtime/ollama/ollama.exe and any companion files supplied
with that runtime. Do not copy only ollama.exe when the package requires
additional DLLs or libraries.

The app does not use an Ollama process installed system-wide or found on PATH.
It launches this runtime on 127.0.0.1:11435 and directs model storage to
../data/models/ollama. Cloud features are disabled by the child-process
environment. Keep the runtime's third-party license notices alongside it.

Ollama is a third-party component and is not included in this source repository.
