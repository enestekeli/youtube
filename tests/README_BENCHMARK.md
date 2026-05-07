# Face Tracking Benchmark Tests

Automated benchmark system for measuring face tracking performance.

## Quick Start

### 1. Prepare Test Data

Create a test dataset:

```bash
mkdir -p data/test_clips/
# Kopyala 10-20 örnek video klip buraya
```

**Önerilen Test Dataseti:**
- 5-10 diyalog sahnesi (frontal faces)
- 3-5 aksiyon sahnesi (hızlı hareket)
- 2-3 karanlık sahne (kötü aydınlatma)
- 2-3 geniş açı çekim (küçük yüzler)

### 2. Run Benchmark

**Tek video test:**
```bash
python tests/benchmark_face_tracking.py --video data/test_clips/sample.mp4
```

**Klasör test:**
```bash
python tests/benchmark_face_tracking.py --test-dir data/test_clips/
```

**Özel çözünürlük:**
```bash
python tests/benchmark_face_tracking.py \
    --test-dir data/test_clips/ \
    --width 1080 \
    --height 1920
```

### 3. View Results

Sonuçlar otomatik olarak şuraya kaydedilir:
- `docs/benchmarks/YYYY-MM-DD_HH-MM-SS_results.json` - Raw data
- `docs/benchmarks/YYYY-MM-DD_HH-MM-SS_results.md` - Formatted report

## Measured Metrics

### Per-Video Metrics

| Metric | Description | Target |
|--------|-------------|--------|
| **Detection Rate** | % of frames where faces detected | >85% |
| **Avg Detection Time** | Time per frame (ms) | <50ms |
| **Pipeline Time** | Total processing time (s) | <5s for 15s video |
| **Pipeline Success** | Did pipeline complete? | 100% |
| **Total Faces** | Number of faces detected | - |
| **Avg Faces/Detection** | Faces per positive detection | ~1-2 |

### Aggregate Metrics

| Metric | Description |
|--------|-------------|
| **Overall Detection Rate** | Average across all videos |
| **Overall Pipeline Success** | % of successful runs |
| **Avg Processing Time** | Mean pipeline execution time |

## Example Output

```
# Face Tracking Benchmark Report

**Generated:** 2026-02-13 14:30:00

## Summary

| Metric | Value |
|--------|-------|
| Total Videos Tested | 15 |
| Successful Pipeline Runs | 14 / 15 (93.3%) |
| Average Face Detection Rate | 87.42% |
| Average Pipeline Time | 3.245s |

## Individual Results

| Video | Duration | FPS | Detection Rate | Avg Det. Time | Pipeline Time | Status |
|-------|----------|-----|----------------|---------------|---------------|--------|
| dialog_scene_01.mp4 | 12.5s | 24 | 95.2% | 32.4ms | 2.8s | ✅ |
| action_scene_02.mp4 | 18.3s | 30 | 78.6% | 41.2ms | 4.2s | ✅ |
| dark_scene_03.mp4 | 10.1s | 24 | 62.3% | 38.7ms | 2.4s | ✅ |
...
```

## Interpreting Results

### Detection Rate

- **>90%:** Excellent (frontal faces, good lighting)
- **80-90%:** Good (typical movie clips)
- **70-80%:** Fair (challenging angles/lighting)
- **<70%:** Poor (profile faces, very dark scenes)

### Processing Time

**Breakdown (30s video):**
- Face detection: ~2.5s (68%)
- Image preprocessing: ~0.6s (18%)
- Filtering pipeline: ~0.4s (12%)
- Misc overhead: ~0.1s (2%)
- **Total:** ~3.6s

**Target:** <5s for 15s video segment

### Pipeline Success

**Common Failure Causes:**
- Video read error
- Corrupted frames
- Out of memory
- Invalid video codec

## Validation Checklist

After running benchmarks, verify:

- [ ] Detection rate matches expected values (~85-90% for frontal faces)
- [ ] Processing time is acceptable (<5s for 15s video)
- [ ] Pipeline success rate is high (>95%)
- [ ] No memory leaks (check with multiple runs)
- [ ] Results are reproducible (run twice, compare)

## Continuous Benchmarking

**Setup automated benchmarks:**

```bash
# Add to CI/CD pipeline
pytest tests/benchmark_face_tracking.py --test-dir data/test_clips/

# Or use cron job (Linux/Mac)
0 2 * * * cd /path/to/project && python tests/benchmark_face_tracking.py --test-dir data/test_clips/
```

## Troubleshooting

### "No video files found"

```bash
# Check directory
ls -la data/test_clips/

# Supported formats: .mp4, .avi, .mov, .mkv, .webm
```

### "Face cascade not initialized"

```bash
# Verify OpenCV installation
python -c "import cv2; print(cv2.data.haarcascades)"

# Should print path like:
# /path/to/site-packages/cv2/data/
```

### "Out of memory"

```bash
# Test with fewer videos
python tests/benchmark_face_tracking.py --video data/test_clips/single.mp4

# Or reduce sample count (edit script)
sample_count = min(15, frame_count)  # Reduce from 30
```

---

**Last Updated:** 2026-02-13
**Script:** `tests/benchmark_face_tracking.py`
**Output:** `docs/benchmarks/`
