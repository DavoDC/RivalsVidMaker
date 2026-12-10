# Speed

Where the time goes when you compile a video, measured on real clips, and what is worth changing next.

## Stage timing

Measured 2026-12-10 on six real 2026 clips (1.88 minutes of video in all), single run each, read only. Bench: a scan, probe and encode of the same six clips; numbers are seconds of work per minute of video.

| Stage | Seconds per video-minute | Notes |
|---|---|---|
| KO scan, Tesseract OCR | 142 | The old path, now only the fallback and the close-call tiebreak |
| KO scan, template (NCC) | 11 | The default for single clips; same tier as OCR on every clip in the 144-clip archive check |
| End-card probe | 3.0 | Serial figure; compile now runs the probes four at a time |
| Encode (concat, stream copy) | 0.3 | No re-encode, so a 15 minute video muxes in seconds |
| Test suite | 25 s wall in all | 1867 tests, parallel |

The scan is the only stage that costs real time, and the template route already cut it by about an order of magnitude. Everything after it is close to disk speed.

## Ranked improvements

1. **Template scan instead of OCR for single clips** (done). 142 to 11 s per video-minute. Proof: the table above and `tests/test_scan_clip_ncc.py`.
2. **Probe end cards in parallel** (done). Four at a time; the probe row is the serial figure. Proof: `TestTrimAll` in `tests/test_compile_plan_trim.py`.
3. **Weighted lanes for long recordings** (done). NVDEC chunks are longer than CPU chunks so every worker finishes together. Proof: `tests/test_ko_ncc_fast.py`.
4. **One OpenCV thread per worker** (rejected). On a real scan it changed 24.3 s to 23.9 s, inside the run-to-run noise, with identical results. A synthetic bench had suggested 9 percent.
5. **A stored low-res proxy** (rejected). Each clip is decoded once, so a proxy cannot pay for itself; uploads and cuts already use the originals by stream copy.

What is left is a background pre-scan, so the scan overlaps the time you spend reviewing the plan. It saves wall time only when scanning is still the slowest step, which it is not any more.
