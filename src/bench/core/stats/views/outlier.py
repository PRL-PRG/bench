"""Flag statistical outliers in a metric's sample values,
porting hyperfine's modified Z-score / MAD test.

References:
- Boris Iglewicz and David Hoaglin (1993), "How to Detect and Handle Outliers".
- <https://en.wikipedia.org/wiki/Median_absolute_deviation>
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence

from bench.core.stats.views.base import BenchmarkViewStatistic
from bench.model.views import BenchmarkView

# Minimum modified Z-score for a datapoint to be an outlier: 1.4826 turns the
# MAD into a standard-deviation estimate, times 10 deviations. Same threshold
# hyperfine uses.
OUTLIER_THRESHOLD = 1.4826 * 10.0


class OutlierDetection(BenchmarkViewStatistic):
    "Mark the found outlier samples. DOes not take into account warmup iterations."
    __slots__ = "threshold"

    def __init__(self, threshold: float = OUTLIER_THRESHOLD) -> None:
        self.threshold = threshold

    def apply_view(self, view: BenchmarkView) -> None:
        for subview in view.group_by(lambda s: s.sample.metric).values():
            samples = [
                s
                for s in subview.get_samples()
                if not s.sample.extra.get("warmup", False)
            ]
            is_outlier = self.get_mask([s.sample.value for s in samples])

            for sview, flag in zip(samples, is_outlier):
                sview.add_sample_extra("outlier", flag)

    def get_mask(self, values: Sequence[float]) -> Sequence[bool]:
        if not values:
            return []

        median = statistics.median(values)
        deviations = [abs(x - median) for x in values]
        mad = statistics.median(deviations)
        if mad == 0:
            return [False] * len(values)
        return [abs((x - median) / mad) > self.threshold for x in values]
