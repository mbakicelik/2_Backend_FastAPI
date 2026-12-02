"""Prometheus uyumlu metrik toplayıcı (P2-9, harici paket olmadan da çalışır)."""
from __future__ import annotations

import threading
from collections import defaultdict
from typing import Dict, Tuple


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.http_requests: Dict[Tuple[str, str, int], int] = defaultdict(int)
        self.vision_measurements_total: int = 0
        self.vision_measurements_failed: int = 0
        self.vision_confidence_sum: float = 0.0
        self.vision_warnings_total: int = 0

    def record_http(self, method: str, path: str, status_code: int) -> None:
        with self._lock:
            self.http_requests[(method, path, status_code)] += 1

    def record_vision_success(self, confidence: float, warning_count: int) -> None:
        with self._lock:
            self.vision_measurements_total += 1
            self.vision_confidence_sum += float(confidence)
            self.vision_warnings_total += int(warning_count)

    def record_vision_failure(self) -> None:
        with self._lock:
            self.vision_measurements_failed += 1

    def render_prometheus(self) -> str:
        lines = [
            "# HELP smart_warehouse_http_requests_total Toplam HTTP istek sayısı",
            "# TYPE smart_warehouse_http_requests_total counter",
        ]
        with self._lock:
            for (method, path, code), count in sorted(self.http_requests.items()):
                lines.append(
                    f'smart_warehouse_http_requests_total{{method="{method}",path="{path}",status="{code}"}} {count}'
                )
            lines.extend([
                "# HELP smart_warehouse_vision_measurements_total Başarılı ArUco ölçüm sayısı",
                "# TYPE smart_warehouse_vision_measurements_total counter",
                f"smart_warehouse_vision_measurements_total {self.vision_measurements_total}",
                "# HELP smart_warehouse_vision_measurements_failed_total Başarısız ArUco ölçüm sayısı",
                "# TYPE smart_warehouse_vision_measurements_failed_total counter",
                f"smart_warehouse_vision_measurements_failed_total {self.vision_measurements_failed}",
                "# HELP smart_warehouse_vision_confidence_avg Ortalama ölçüm güven skoru",
                "# TYPE smart_warehouse_vision_confidence_avg gauge",
                f"smart_warehouse_vision_confidence_avg {(self.vision_confidence_sum / self.vision_measurements_total) if self.vision_measurements_total else 0.0:.4f}",
                "# HELP smart_warehouse_vision_warnings_total Ölçüm uyarı toplamı",
                "# TYPE smart_warehouse_vision_warnings_total counter",
                f"smart_warehouse_vision_warnings_total {self.vision_warnings_total}",
            ])
        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
