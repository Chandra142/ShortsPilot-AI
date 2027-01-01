# Measured Hardware Resource Report & Low-RAM Investigation

**Actual Test Machine:** Microsoft Windows 11 Home Single Language (10.0.26300) • 12th Gen Intel Core i3-1215U (6C/8T) • `7916.5 MB` RAM (~8 GB) • `~18.55 GB` free disk (C:)

## Why the Earlier Test Recorded Only 545.2 MB Available RAM

1. **System baseline already tight:** Running `Get-Process` showed `Memory Compression` (`811.5 MB`), `chrome` (~`890 MB`), `Antigravity IDE` (~`705 MB`), `agy` (`283.4 MB`), `MsMpEng` (`237.8 MB`), `explorer` (`195.9 MB`), and `ChatGPT` (`128.4 MB`) left only `663–930 MB` free **before** ShortsPilot started.
2. **Pre-flight guard defaulted to warn-only:** `ShortsPipeline.run` previously defaulted to `enforce_resource_limits=False`, so it logged the warning (`910 MB < 1536 MB`) and rendered anyway.
3. **One-shot check only:** RAM and disk were not re-checked between downloads, TTS synthesis, and individual FFmpeg scenes.
4. **2× supersampling:** `render_image_scene` scaled to `1440×2560` before `zoompan`.

## Changes Applied & Measured Before vs. After

- Enabled continuous mid-pipeline RAM/disk checks (`enforce_resource_limits=True` by default, `MIN_AVAILABLE_RAM_MB=1024`, `CRITICAL_MIN_AVAILABLE_RAM_MB=400`) that cleanly pause jobs into `PAUSED_RESOURCES` while preserving finished scene renders.
- Removed 2× `1440×2560` supersampling and added low-memory x264 flags (`-rc-lookahead 10 -refs 1 -bf 0`, `-threads 2`).

| Metric | Before Tuning (`vid_6fdfb12f794c`) | After Tuning (Temp Benchmark) |
|---|---|---|
| Wall-clock render time | `28.67 s` | **`22.01 s`** (-23%) |
| Peak Python RSS | `59.2 MB` | `62.4 MB` |
| Peak child RSS (FFmpeg/eSpeak) | `525.8 MB` | **`505.7 MB`** (-20.1 MB) |
| Peak combined RSS | `571.2 MB` | **`550.2 MB`** (-21.0 MB) |
| Min available system RAM | `545.2 MB` (warned only) | `392.8 MB` (opt-out test; active guard now pauses <400 MB) |
| Output MP4 size | `1.49 MB` | `1.87 MB` |
| Quality Check | `PASS` | `PASS` |

## Live Cloud-Powered Short (`vid_282e8ad78dd0`) Resource & Timing Evidence

- **Initial full cloud run (`job_16d68713e7ff`, script + 6 TTS scenes + Wikimedia + render):**
  - Total wall time: `445.99 s` (incl. `6.22 s` Gemini LLM, `100.78 s` Gemini 3.8 TTS across 6 scenes — free-tier queue variance `2.74–58.45 s` — plus rate-paced Wikimedia collection at `10 req/min`, plus FFmpeg render).
  - Peak Python RSS: `126.7 MB`
  - Peak child RSS (FFmpeg): `568.1 MB`
  - Peak combined RSS: `606.7 MB`
  - Min available system RAM: `289.1 MB` (brief mid-scene dip while system started at `845 MB` free; process completed safely without OOM/crash)
  - Max CPU: `98.2%` • Max system RAM used: `96.3%`
  - Samples: `685` at `0.5 s` interval
- **Visual-upgrade re-finalization (6 verified Wikimedia photos, `libass` cover, `.m4a` mux, QC):**
  - Finalize + cover + QC wall time: `10.64 s`
  - Peak Python RSS: `48.5 MB` • Peak child RSS: `587.6 MB` • Peak combined RSS: `624.1 MB`
  - Min available system RAM: `698.2 MB` • Final MP4 size: `8.85 MB` (`9,275,992` bytes)

*(Sampled via `psutil` at `0.5 s` intervals; sub-500 ms spikes may be missed. Close browser/heavy IDE apps for smooth rendering with >1 GB RAM headroom.)*
