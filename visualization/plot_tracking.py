"""
Face Tracking Visualization Tools
Generate diagrams and plots for documentation
"""

import numpy as np
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
from pathlib import Path


def plot_filtering_stages():
    """
    Visualize the 5-stage filtering pipeline with sample tracking data
    """
    # Generate synthetic tracking data
    np.random.seed(42)
    time_points = np.linspace(0, 15, 200)  # 15 seconds, 200 samples

    # 1. Raw detection (with noise and jumps)
    base_trajectory = 500 + 100 * np.sin(0.5 * time_points) + 50 * np.cos(1.2 * time_points)
    raw_noise = np.random.normal(0, 25, len(time_points))
    # Add some detection jumps (false detections)
    raw_noise[50:55] += 150
    raw_noise[120:125] -= 120
    raw_detection = base_trajectory + raw_noise

    # 2. Raw jump limited (220 px/s limit)
    raw_limited = [raw_detection[0]]
    for i in range(1, len(raw_detection)):
        dt = time_points[i] - time_points[i-1]
        max_step = 220 * dt
        prev = raw_limited[-1]
        current = raw_detection[i]
        clamped = max(prev - max_step, min(prev + max_step, current))
        raw_limited.append(clamped)
    raw_limited = np.array(raw_limited)

    # 3. Median filtered (window=5)
    median_filtered = np.copy(raw_limited)
    window = 5
    half = window // 2
    for i in range(len(raw_limited)):
        lo = max(0, i - half)
        hi = min(len(raw_limited), i + half + 1)
        median_filtered[i] = np.median(raw_limited[lo:hi])

    # 4. EMA smoothed (alpha=0.38)
    alpha = 0.38
    ema_smoothed = [median_filtered[0]]
    for val in median_filtered[1:]:
        ema_val = alpha * val + (1 - alpha) * ema_smoothed[-1]
        ema_smoothed.append(ema_val)
    ema_smoothed = np.array(ema_smoothed)

    # 5. Acceleration limited (final output)
    max_accel = 420  # px/s²
    final_output = [ema_smoothed[0]]
    prev_speed = 0
    for i in range(1, len(ema_smoothed)):
        dt = time_points[i] - time_points[i-1]
        desired_speed = (ema_smoothed[i] - final_output[-1]) / dt
        max_speed_delta = max_accel * dt
        speed = max(prev_speed - max_speed_delta, min(prev_speed + max_speed_delta, desired_speed))
        x = final_output[-1] + speed * dt
        final_output.append(x)
        prev_speed = speed
    final_output = np.array(final_output)

    # Create the plot
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10))

    # Top plot: All stages
    ax1.plot(time_points, raw_detection, 'o-', alpha=0.3, linewidth=0.5,
             markersize=2, label='1. Raw Detection', color='red')
    ax1.plot(time_points, raw_limited, '-', alpha=0.4, linewidth=1,
             label='2. Jump Limited', color='orange')
    ax1.plot(time_points, median_filtered, '-', alpha=0.6, linewidth=1.5,
             label='3. Median Filtered', color='yellow')
    ax1.plot(time_points, ema_smoothed, '-', alpha=0.8, linewidth=2,
             label='4. EMA Smoothed', color='cyan')
    ax1.plot(time_points, final_output, '-', linewidth=2.5,
             label='5. Final Output (Accel Limited)', color='lime')

    ax1.set_xlabel('Time (seconds)', fontsize=12)
    ax1.set_ylabel('Crop X Position (pixels)', fontsize=12)
    ax1.set_title('5-Stage Face Tracking Filtering Pipeline', fontsize=14, fontweight='bold')
    ax1.legend(loc='upper right', fontsize=10)
    ax1.grid(True, alpha=0.3)
    ax1.set_xlim(0, 15)

    # Bottom plot: Compare raw vs final
    ax2.plot(time_points, raw_detection, 'o-', alpha=0.4, linewidth=1,
             markersize=2, label='Raw Detection (Noisy)', color='red')
    ax2.plot(time_points, final_output, '-', linewidth=3,
             label='Final Output (Smooth)', color='lime')

    ax2.set_xlabel('Time (seconds)', fontsize=12)
    ax2.set_ylabel('Crop X Position (pixels)', fontsize=12)
    ax2.set_title('Before vs After: Noise Reduction Effect', fontsize=14, fontweight='bold')
    ax2.legend(loc='upper right', fontsize=11)
    ax2.grid(True, alpha=0.3)
    ax2.set_xlim(0, 15)

    # Add annotation for jump detection
    ax2.annotate('Detection Jump\n(Suppressed)',
                xy=(time_points[52], raw_detection[52]),
                xytext=(time_points[52] + 2, raw_detection[52] + 80),
                arrowprops=dict(arrowstyle='->', color='red', lw=2),
                fontsize=10, color='red', fontweight='bold')

    plt.tight_layout()
    output_path = Path(__file__).parent.parent / 'docs' / 'images' / 'filtering_stages.png'
    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"    Saved: {output_path}")
    plt.close()


def plot_segment_adaptation():
    """
    Visualize how parameters adapt based on segment duration
    """
    segment_durations = np.linspace(0, 40, 100)

    # Alpha values
    alpha_values = []
    for dur in segment_durations:
        if dur >= 18:
            alpha_values.append(0.22)  # Long segment
        else:
            alpha_values.append(0.38)  # Short segment

    # Max pan speed
    max_speeds = []
    for dur in segment_durations:
        if dur >= 18:
            max_speeds.append(140)
        else:
            max_speeds.append(220)

    # Max pan acceleration
    max_accels = []
    for dur in segment_durations:
        if dur >= 18:
            max_accels.append(260)
        else:
            max_accels.append(420)

    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 10))

    # Alpha
    ax1.plot(segment_durations, alpha_values, linewidth=3, color='blue')
    ax1.axvline(x=18, color='red', linestyle='--', linewidth=2, label='Threshold (18s)')
    ax1.set_ylabel('Alpha (EMA)', fontsize=11)
    ax1.set_title('Segment Duration Adaptation', fontsize=14, fontweight='bold')
    ax1.legend()
    ax1.grid(True, alpha=0.3)
    ax1.set_ylim(0.15, 0.45)

    # Max Speed
    ax2.plot(segment_durations, max_speeds, linewidth=3, color='green')
    ax2.axvline(x=18, color='red', linestyle='--', linewidth=2, label='Threshold (18s)')
    ax2.set_ylabel('Max Pan Speed (px/s)', fontsize=11)
    ax2.legend()
    ax2.grid(True, alpha=0.3)
    ax2.set_ylim(100, 250)

    # Max Acceleration
    ax3.plot(segment_durations, max_accels, linewidth=3, color='purple')
    ax3.axvline(x=18, color='red', linestyle='--', linewidth=2, label='Threshold (18s)')
    ax3.set_xlabel('Segment Duration (seconds)', fontsize=11)
    ax3.set_ylabel('Max Pan Accel (px/s²)', fontsize=11)
    ax3.legend()
    ax3.grid(True, alpha=0.3)
    ax3.set_ylim(200, 450)

    plt.tight_layout()
    output_path = Path(__file__).parent.parent / 'docs' / 'images' / 'segment_adaptation.png'
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"    Saved: {output_path}")
    plt.close()


def plot_cpu_profiling():
    """
    Visualize CPU profiling breakdown
    """
    labels = ['Face Detection\n(detectMultiScale)', 'Image Processing\n(cvtColor + equalizeHist)',
              'NumPy Filtering\n(5 stages)', 'Loop Overhead\n& Misc']
    sizes = [68, 18, 12, 2]
    colors = ['#ff6b6b', '#4ecdc4', '#45b7d1', '#96ceb4']
    explode = (0.1, 0, 0, 0)  # Explode first slice (bottleneck)

    fig, ax = plt.subplots(figsize=(10, 7))
    wedges, texts, autotexts = ax.pie(sizes, explode=explode, labels=labels, colors=colors,
                                        autopct='%1.1f%%', shadow=True, startangle=90,
                                        textprops={'fontsize': 11, 'fontweight': 'bold'})

    # Make percentage text more visible
    for autotext in autotexts:
        autotext.set_color('white')
        autotext.set_fontsize(13)
        autotext.set_fontweight('bold')

    ax.set_title('Face Tracking CPU Usage Breakdown\n(30s video, ~2.8s total overhead)',
                 fontsize=14, fontweight='bold', pad=20)

    # Add legend with timings
    legend_labels = [
        'Face Detection: 68% (~2.3s)',
        'Image Processing: 18% (~0.6s)',
        'Filtering Pipeline: 12% (~0.4s)',
        'Misc Overhead: 2% (~0.1s)'
    ]
    ax.legend(legend_labels, loc='upper left', bbox_to_anchor=(1, 0, 0.5, 1), fontsize=10)

    plt.tight_layout()
    output_path = Path(__file__).parent.parent / 'docs' / 'images' / 'cpu_profiling.png'
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"    Saved: {output_path}")
    plt.close()


def create_ascii_pipeline_diagram():
    """
    Create ASCII art pipeline diagram
    """
    diagram = """
╔══════════════════════════════════════════════════════════════════════════════╗
║                    FACE TRACKING PIPELINE - AKIŞ DİYAGRAMI                   ║
╚══════════════════════════════════════════════════════════════════════════════╝

┌─────────────┐
│ Video Frame │
│  (1920x1080)│
└──────┬──────┘
       │
       ▼
┌─────────────────────────┐
│  Grayscale Conversion   │  ← cv2.cvtColor(frame, COLOR_BGR2GRAY)
│  Histogram Equalization │  ← cv2.equalizeHist(gray)
└───────────┬─────────────┘
            │
            ▼
┌──────────────────────────────┐
│  Haar Cascade Detection      │  ← face_cascade.detectMultiScale()
│  Returns: [(x, y, w, h), …]  │
└───────────┬──────────────────┘
            │
            ├─── Yüz Bulundu? ────┐
            │                      │
          [YES]                  [NO]
            │                      │
            ▼                      ▼
    ┌──────────────┐      ┌─────────────────┐
    │ Single-Face  │      │ Fallback Logic  │
    │   Locking    │      │ • Hold last 1.6s│
    │ (150px jump) │      │ • Center return │
    └──────┬───────┘      └────────┬────────┘
           │                       │
           └───────────┬───────────┘
                       │
                       ▼
            ┌─────────────────────┐
            │  Deadband Filter    │  ← if |Δx| < 22px: x = prev_x
            │   (22px threshold)  │
            └──────────┬──────────┘
                       │
                       ▼
            ╔═══════════════════════╗
            ║ 5-STAGE FILTERING     ║
            ╚═══════════════════════╝
                       │
    ┌──────────────────┼──────────────────┐
    │                  │                  │
    ▼                  ▼                  ▼
┌────────┐      ┌───────────┐     ┌──────────┐
│Stage 1:│      │ Stage 2:  │     │Stage 3:  │
│  Jump  │  →   │  Median   │  →  │   EMA    │
│ Limiter│      │  Filter   │     │Smoothing │
│220px/s │      │ (win=5)   │     │α=0.22/38 │
└────────┘      └───────────┘     └────┬─────┘
                                       │
                       ┌───────────────┘
                       │
    ┌──────────────────┼──────────────────┐
    │                  │                  │
    ▼                  ▼                  ▼
┌────────┐      ┌───────────┐     ┌──────────┐
│Stage 4:│      │ Stage 5:  │     │ Output:  │
│ Accel  │  →   │   Noise   │  →  │ FFmpeg   │
│ Limit  │      │ Suppress  │     │ Crop Expr│
│420px/s²│      │(long seg) │     │  x(t)    │
└────────┘      └───────────┘     └────┬─────┘
                                       │
                                       ▼
                            ┌──────────────────────┐
                            │  FFmpeg Crop Filter  │
                            │  crop=1440:1920:x:0  │
                            │  x = dynamic expr    │
                            └──────────┬───────────┘
                                       │
                                       ▼
                            ┌──────────────────────┐
                            │   Final Video Output │
                            │      (1440x1920)     │
                            └──────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
Legend:
  ┌─────┐  = Process Step
  ╔═════╗  = Major Component
  →       = Data Flow
  ├───    = Decision Branch
═══════════════════════════════════════════════════════════════════════════════
"""

    output_path = Path(__file__).parent.parent / 'docs' / 'images' / 'pipeline_diagram.txt'
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(diagram, encoding='utf-8')
    print(f"    Saved: {output_path}")


def generate_all_visualizations():
    """
    Generate all documentation visualizations
    """
    print("=== Generating Face Tracking Visualizations ===\n")

    try:
        print("[1/4] Creating filtering stages plot...")
        plot_filtering_stages()

        print("[2/4] Creating segment adaptation plot...")
        plot_segment_adaptation()

        print("[3/4] Creating CPU profiling chart...")
        plot_cpu_profiling()

        print("[4/4] Creating ASCII pipeline diagram...")
        create_ascii_pipeline_diagram()

        print("\n=== All visualizations generated successfully! ===")
        print("Output directory: docs/images/")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    generate_all_visualizations()
