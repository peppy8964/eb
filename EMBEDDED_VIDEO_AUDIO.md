# Embedded HTML5 video: local audio + visual analysis

The engine detects an HTML5 video once per lesson. It reads accessible media through the authenticated browser request context (or a same-frame blob URL), extracts mono 16 kHz audio with FFmpeg, and transcribes speech locally with faster-whisper `small` (CPU/int8). The transcript is passed to Ollama alongside up to six visual frames when the selected model supports images.

The first transcription downloads the Whisper model into its normal local cache. This requires internet once and may take time. Video bytes and WAV files are held in a temporary directory and removed after transcription. Media >80 MiB, DRM-protected streams, unsupported MSE/HLS manifests, or inaccessible sources fall back to visual/question reasoning, with an explicit log explaining why. No bypass of media access controls is attempted.

Windows runtime validation is required, especially for blob/MSE players. Existing YouTube handling, humanization, answer validation, and diagnostic exports are preserved.
