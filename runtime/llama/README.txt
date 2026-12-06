llama.cpp runtime bundle

The ready-to-run Windows package includes two app-local llama.cpp builds:
- cpu: portable CPU inference fallback
- vulkan: GPU inference backend for compatible Windows graphics drivers

The app checks available Vulkan devices and tries Vulkan first. If a usable Vulkan device is not detected or the Vulkan server fails to initialize, the app falls back to CPU inference.

The actual runtime files are fetched by scripts/prepare-engine.ps1 during setup or Windows packaging. The script also stores a build manifest and third-party license notice here.

No system-wide Ollama, Python, separate model runtime installation, or external local server is required for the ready-to-run Windows ZIP. The included app and runtimes are Windows x64. Model files and all app-managed data are stored below the app's data directory.
