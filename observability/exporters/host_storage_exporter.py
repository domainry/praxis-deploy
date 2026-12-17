#!/usr/bin/env python3
"""Read-only Host/DataDir/Volume Storage Exporter (P1-02).

Distinguishes source scope explicitly:
- source="macos_host" | "docker_vm" | "data_dir" | "docker_volume"
- Exports real available bytes, total bytes, inode availability, and growth rate.
- NEVER requires Docker write/exec privileges.
"""

from __future__ import annotations

import os
import pathlib
import time
from typing import Any


def collect_path_metrics(path: str, source: str, label_name: str) -> dict[str, Any]:
    p = pathlib.Path(path)
    if not p.exists():
        return {
            "source": source,
            "path_label": label_name,
            "available": False,
            "size_bytes": 0,
            "avail_bytes": 0,
            "inodes_total": 0,
            "inodes_free": 0,
        }
    st = os.statvfs(p)
    return {
        "source": source,
        "path_label": label_name,
        "available": True,
        "size_bytes": st.f_frsize * st.f_blocks,
        "avail_bytes": st.f_frsize * st.f_bavail,
        "inodes_total": st.f_files,
        "inodes_free": st.f_favail,
        "collected_at": time.time(),
    }


def render_prometheus(samples: list[dict[str, Any]]) -> str:
    lines = [
        "# HELP praxis_storage_target_available Whether the storage target path is accessible (1=up, 0=missing)",
        "# TYPE praxis_storage_target_available gauge",
        "# HELP praxis_storage_size_bytes Total filesystem bytes for labeled storage target",
        "# TYPE praxis_storage_size_bytes gauge",
        "# HELP praxis_storage_avail_bytes Available filesystem bytes for labeled storage target",
        "# TYPE praxis_storage_avail_bytes gauge",
        "# HELP praxis_storage_inodes_total Total inodes for labeled storage target",
        "# TYPE praxis_storage_inodes_total gauge",
        "# HELP praxis_storage_inodes_free Free inodes for labeled storage target",
        "# TYPE praxis_storage_inodes_free gauge",
    ]
    for s in samples:
        lbl = f'source="{s["source"]}",target="{s["path_label"]}"'
        lines.append(f'praxis_storage_target_available{{{lbl}}} {1 if s["available"] else 0}')
        if s["available"]:
            lines.append(f'praxis_storage_size_bytes{{{lbl}}} {s["size_bytes"]}')
            lines.append(f'praxis_storage_avail_bytes{{{lbl}}} {s["avail_bytes"]}')
            lines.append(f'praxis_storage_inodes_total{{{lbl}}} {s["inodes_total"]}')
            lines.append(f'praxis_storage_inodes_free{{{lbl}}} {s["inodes_free"]}')
    return "\n".join(lines) + "\n"
