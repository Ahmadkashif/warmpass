# Third-party material

The code and docs in this repo are MIT-licensed (see `LICENSE`). No model or dataset is committed. The callers, patients, birth dates, phone numbers, greetings and practice documents were written for this portfolio and are invented. Phone numbers use the 555-01xx range, which is kept for fiction.

**Models, taken from earlier builds and never committed**

| Model | Source | Licence |
|---|---|---|
| faster-whisper `base.en`, converted by Systran from OpenAI's Whisper | `Systran/faster-whisper-base.en` on Hugging Face | MIT |
| Kokoro-82M by hexgrad, ONNX version, with its voices. Four of them (`bf_emma`, `bm_george`, `am_fenrir`, `af_sarah`) are used only for the held-out clips | `onnx-community/Kokoro-82M-v1.0-ONNX` on Hugging Face | Apache-2.0 |
| Silero VAD, from its Python package | `snakers4/silero-vad` | MIT |
| all-MiniLM-L6-v2, used by P10's document search | `sentence-transformers/all-MiniLM-L6-v2` on Hugging Face | Apache-2.0 |
| Qwen2.5-0.5B-Instruct by the Qwen team, 4-bit file made in P10, only with `--model-words` | `Qwen/Qwen2.5-0.5B-Instruct` on Hugging Face | Apache-2.0 |

**Used at run time, not distributed here**

`espeakng-loader` carries the espeak-ng library, which is GPL-3.0. It is an installed dependency that turns text into phonemes. No espeak-ng code or data is in this repo.

**Audio made by the build**

No audio is committed. The demo writes `p18_phoneagent/outputs/demo_caller.wav` and `demo_nurse.wav` each time it runs; git ignores them. They and the deck's sound files are synthetic speech made with Kokoro voices. No real person was recorded.

**Names**

Twilio, Deepgram and Claude are named because their public documents or price pages were read. None of their services was used by this build, and none of them has anything to do with it.

## Telemetry in onnxruntime

The shared environment has onnxruntime 1.31.1, which includes a client for Microsoft's telemetry collector and keeps a device ID and an event queue in `~/.cache/Microsoft/DeveloperTools/.onnxruntime/`. `./vl` sets `ORT_DISABLE_TELEMETRY=1`, so any run here that loads onnxruntime, directly or through another library, leaves it off. In a test with a fresh cache folder, that setting stopped it writing either file. Runs made before 24 December 2026 did not have it set.
