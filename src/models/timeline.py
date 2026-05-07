"""
Central authority for timing and synchronization across the pipeline.
"""

from dataclasses import dataclass, field
from typing import List, Tuple
from config.settings import settings

@dataclass
class Timeline:
    """ 
    The 'Master Clock' of a video session. 
    Determined primarily by the narration audio duration.
    """
    duration: float = 0.0
    xfade_duration: float = settings.video_transition_duration
    
    # List of (start_ts, end_ts) for video segments
    video_segments: List[Tuple[float, float]] = field(default_factory=list)
    
    # Subtitle windows with text and timing
    subtitles: List[dict] = field(default_factory=list)

    def calculate_video_loop(self, segments: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
        """ 
        Advanced looping logic: calculate exactly how many segments 
        (and what crops) are needed to fill the master duration precisely.
        """
        if not segments:
            return []

        out: List[Tuple[float, float]] = []
        acc_duration = 0.0
        
        while acc_duration < self.duration:
            for s, e in segments:
                seg_dur = e - s
                
                # If this is not the first segment, we have an overlap (xfade)
                overlap = self.xfade_duration if out else 0.0
                
                # Check if adding this segment (minus overlap) exceeds master duration
                remaining = self.duration - acc_duration
                
                if (seg_dur - overlap) > remaining:
                    # Crop this final segment to fit exactly
                    actual_seg_dur = remaining + overlap
                    out.append((s, s + actual_seg_dur))
                    acc_duration += (actual_seg_dur - overlap)
                    break
                else:
                    out.append((s, e))
                    acc_duration += (seg_dur - overlap)
                
                if acc_duration >= self.duration:
                    break
                    
        self.video_segments = out
        return out

    def get_effective_duration(self) -> float:
        """ Returns the target duration all modules must respect. """
        return self.duration
