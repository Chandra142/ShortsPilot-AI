# Third-Party Licenses and Attributions

ShortsPilot AI distinguishes between **software licenses**, **AI model terms**, and **media usage licenses**.

## Core Software Dependencies

| Component | Purpose | License | Official Source |
|---|---|---|---|
| Python 3.11 | Runtime | PSF License | https://docs.python.org/3.11/ |
| Streamlit | Local dashboard UI | Apache-2.0 | https://streamlit.io/ |
| google-genai | Official Google Gemini API SDK | Apache-2.0 | https://github.com/googleapis/python-genai |
| Pydantic | Strict schema validation | MIT | https://docs.pydantic.dev/ |
| Pillow | Procedural visuals and cover art | HPND (MIT-like) | https://python-pillow.org/ |
| psutil | System RAM/CPU/disk monitoring | BSD-3-Clause | https://github.com/giampaolo/psutil |
| Requests | HTTP client for Groq/Pexels | Apache-2.0 | https://requests.readthedocs.io/ |
| python-dotenv | `.env` configuration loader | BSD-3-Clause | https://github.com/theskumar/python-dotenv |
| pytest | Automated testing | MIT | https://pytest.org/ |
| SQLite | Embedded database | Public Domain | https://www.sqlite.org/ |
| FFmpeg / FFprobe (Gyan full build) | Media encoding, decoding, libass | GPLv3 (build includes GPL codecs like libx264) | https://ffmpeg.org/ |
| eSpeak NG (optional/installed offline TTS) | Offline Hindi speech synthesis | GPLv3 | https://github.com/espeak-ng/espeak-ng |

## Optional Integrations

| Component | Purpose | License / Terms | Official Source |
|---|---|---|---|
| google-api-python-client | YouTube Data API v3 | Apache-2.0 | https://github.com/googleapis/google-api-python-client |
| google-auth-oauthlib | Desktop OAuth flow | Apache-2.0 | https://github.com/googleapis/google-auth-library-python-oauthlib |
| Ollama | Optional local LLM runner | MIT | https://ollama.com/ |
| Qwen2.5 1.5B (optional) | Local quantized LLM weights | Apache-2.0 (verify tag before pull) | https://ollama.com/library/qwen2.5 |

## Fonts & Media Assets

| Asset | Purpose | License | Source |
|---|---|---|---|
| Noto Sans Devanagari | Devanagari subtitle & cover typography | SIL Open Font License 1.1 (OFL) | https://github.com/notofonts/devanagari |
| Nirmala UI (Windows OS fallback) | OS-installed fallback Devanagari font | Microsoft Windows EULA (do not redistribute font file) | Windows System Fonts |
| Procedural backgrounds | Mathematically drawn frames in `core/background_generator.py` | Original work (MIT) | Generated locally |
| Pexels footage (optional) | Stock vertical clips/photos | Pexels License (no unmodified redistribution; store creator attribution) | https://www.pexels.com/terms-of-service/ |

## AI Service Terms

- **Google Gemini API**: Governed by the Gemini API Additional Terms of Service (https://ai.google.dev/gemini-api/terms). Free-tier requests may have different data retention/usage terms than paid-tier requests.
- **Groq API (optional)**: Governed by Groq Terms of Service (https://console.groq.com/).
- **YouTube Data API v3 (optional)**: Governed by YouTube API Services Terms of Service (https://developers.google.com/youtube/terms/api-services-tos).
