# subtrans — Video Subtitle Translation System

Automated subtitle generation and translation for video content.
Uses AssemblyAI for speech recognition and DeepL for machine translation.

## Quick Start

```bash
pip install -r requirements.txt
streamlit run main.py
```

App opens at `http://localhost:8501`.

## Configuration

Create a `.env` file in the project root:

```
ASSEMBLYAI_API_KEY=your_key_here
DEEPL_API_KEY=your_key_here
```

Get keys from:
- AssemblyAI: https://www.assemblyai.com/
- DeepL: https://www.deepl.com/pro-api

## Requirements

- Python 3.8+
- FFmpeg installed and on PATH

## Supported Formats

**Video input:** MP4, AVI, MOV, MKV, WMV, FLV, WEBM, M4V, 3GP, OGV, TS, MTS, M2TS

**Subtitle output:** SRT, VTT, ASS

## Project Structure

```
video-subtitle-translator/
├── main.py                  # Streamlit entry point
├── requirements.txt
├── .env                     # API keys (not committed)
├── subtrans/
│   ├── core/                # Transcription, translation, config
│   │   ├── transcriber.py   # AssemblyAI wrapper
│   │   ├── translator.py    # DeepL wrapper
│   │   ├── settings.py      # Env/config management
│   │   └── log.py           # Logging setup
│   ├── media/               # Video/audio processing
│   │   ├── ffmpeg_ops.py    # FFmpeg operations
│   │   └── formats.py       # SRT/VTT/ASS writers
│   ├── sync/                # Timing & synchronization
│   │   ├── timing.py        # Word-level timing
│   │   ├── blocks.py        # Block stabilization
│   │   ├── audio_analysis.py # Audio feature analysis
│   │   ├── utterances.py    # Utterance segmentation
│   │   └── renderer.py      # Anti-flicker rendering
│   ├── ui/                  # Streamlit interface
│   │   ├── app.py           # Main application
│   │   └── widgets.py       # UI components
│   └── compat/              # Legacy compatibility shims
└── src/                     # (deprecated, kept for reference)
```

## How It Works

1. Upload a video file
2. Audio is extracted (16kHz mono WAV, optimal for ASR)
3. AssemblyAI transcribes with word-level timestamps + speaker detection
4. DeepL translates to target language
5. Audio sync correction aligns subtitles precisely
6. Subtitles are rendered (multiple display modes available)
7. FFmpeg burns subtitles into the output video

## Display Modes

- **Smooth progressive** — words appear in stable groups, no flicker
- **Stable blocks** — larger fixed blocks, minimal transitions
- **Fade transitions** — overlapping groups with fade effects
- **YouTube style** — words accumulate progressively
- **Individual** — one word at a time

## Troubleshooting

**FFmpeg not found:**
```bash
# Windows
choco install ffmpeg
# or: winget install ffmpeg

# macOS
brew install ffmpeg

# Linux
sudo apt install ffmpeg
```

**librosa import errors:** librosa is optional. Audio sync features
will be disabled if it's not installed, but everything else works.

## Author

Grzegorz Fijałkowski — Master's thesis project
