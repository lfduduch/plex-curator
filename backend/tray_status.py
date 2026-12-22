from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from PIL import Image, ImageDraw

from backend.models import DownloadJob

ACTIVE_DOWNLOAD_STATUSES = {"queued", "inspecting", "downloading", "organizing", "paused", "paused_vpn"}
WORKING_DOWNLOAD_STATUSES = {"queued", "inspecting", "downloading", "organizing"}

# Win32 NOTIFYICONDATAW fixed buffer limits (including NUL terminator)
MAX_TOOLTIP_LEN = 124
MAX_NOTIFY_TITLE_LEN = 60
MAX_NOTIFY_MSG_LEN = 240


def _truncate(text: str, max_len: int) -> str:
    clean = (text or "").replace("\r", "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max(1, max_len - 1)].rstrip() + "…"


def format_speed_pt(speed_mb_s: float) -> str:
    val = max(0.0, float(speed_mb_s or 0.0))
    if val >= 100.0:
        return f"{val:.0f} MB/s"
    if val >= 1.0:
        return f"{val:.1f}".replace(".", ",") + " MB/s"
    kb = val * 1024.0
    if kb >= 1.0:
        return f"{kb:.0f} KB/s"
    return "0 KB/s"


def format_eta_pt(eta_seconds: Optional[int]) -> str:
    if eta_seconds is None or eta_seconds <= 0:
        return ""
    sec = int(eta_seconds)
    if sec < 60:
        return f"{sec}s"
    mins = sec // 60
    if mins < 60:
        return f"{mins}min"
    hours = mins // 60
    rem_mins = mins % 60
    if rem_mins == 0:
        return f"{hours}h"
    return f"{hours}h {rem_mins}min"


def format_job_label(job: DownloadJob) -> str:
    title = (job.show_title or "Download").strip()
    if job.media_type == "movie":
        if job.show_year:
            return f"{title} ({job.show_year})"
        return title
    return f"{title} S{int(job.season):02d}E{int(job.episode):02d}"


def progress_to_bucket(progress: float) -> int:
    clamped = max(0.0, min(100.0, float(progress or 0.0)))
    if clamped >= 99.5:
        return 100
    return int(clamped // 5) * 5


@dataclass
class TraySnapshot:
    state: str  # "idle" | "downloading" | "paused_vpn" | "error"
    progress: float
    progress_bucket: int
    speed_mb_s: float
    active_count: int
    paused_vpn_count: int
    tooltip: str
    menu_status_line: str
    active_lines: list[str] = field(default_factory=list)


@dataclass
class TrayNotificationEvent:
    job_id: str
    kind: str  # "completed" | "error" | "warning"
    title: str
    message: str


def summarize_tray_state(
    jobs: Iterable[DownloadJob],
    app_name: str = "Plex Curator",
    app_version: str = "1.1.0",
    recent_error_title: Optional[str] = None,
) -> TraySnapshot:
    all_jobs = list(jobs)
    working = [j for j in all_jobs if j.status in WORKING_DOWNLOAD_STATUSES]
    paused_vpn = [j for j in all_jobs if j.status == "paused_vpn"]
    paused_manual = [j for j in all_jobs if j.status == "paused"]
    active = working + paused_vpn + paused_manual

    if working:
        working_sorted = sorted(
            working,
            key=lambda j: (
                0 if j.status == "downloading" else (1 if j.status == "organizing" else 2),
                -float(j.progress or 0.0),
            ),
        )
        avg_progress = sum(max(0.0, min(100.0, float(j.progress or 0.0))) for j in working_sorted) / len(working_sorted)
        total_speed = sum(max(0.0, float(j.download_speed_mb_s or 0.0)) for j in working_sorted)
        speed_txt = format_speed_pt(total_speed)
        pct_txt = f"{avg_progress:.0f}%" if avg_progress >= 10 or avg_progress == 0 else f"{avg_progress:.1f}".replace(".", ",") + "%"

        lead = working_sorted[0]
        lead_label = format_job_label(lead)

        if len(working_sorted) == 1:
            if lead.status == "organizing":
                header = f"{app_name} · Organizando no Plex (100%)"
                menu_status = "⚙ Organizando no Plex (100%)"
            elif lead.status in ("queued", "inspecting") and avg_progress < 0.1 and total_speed <= 0:
                header = f"{app_name} · Conectando peers…"
                menu_status = "⬇ Conectando peers…"
            else:
                header = f"{app_name} · {pct_txt} · {speed_txt}"
                menu_status = f"⬇ Baixando: {pct_txt} · {speed_txt}"
            tooltip = _truncate(f"{header}\n{lead_label}", MAX_TOOLTIP_LEN)
        else:
            extra = len(working_sorted) - 1
            header = f"{app_name} · {len(working_sorted)} downloads · {pct_txt} · {speed_txt}"
            menu_status = f"⬇ {len(working_sorted)} downloads: {pct_txt} · {speed_txt}"
            tooltip = _truncate(f"{header}\n{lead_label} (+{extra})", MAX_TOOLTIP_LEN)

        active_lines: list[str] = []
        for j in working_sorted[:3]:
            lbl = _truncate(format_job_label(j), 36)
            if j.status == "organizing":
                active_lines.append(f"• {lbl} — Organizando no Plex…")
            elif j.status in ("queued", "inspecting") and (j.progress or 0.0) < 0.1 and (j.download_speed_mb_s or 0.0) <= 0:
                active_lines.append(f"• {lbl} — Buscando peers…")
            else:
                jpct = f"{float(j.progress or 0.0):.0f}%"
                jspd = format_speed_pt(j.download_speed_mb_s)
                jeta = format_eta_pt(j.eta_seconds)
                suffix = f" · {jeta}" if jeta else ""
                active_lines.append(f"• {lbl} — {jpct} · {jspd}{suffix}")
        if len(working_sorted) > 3:
            active_lines.append(f"• +{len(working_sorted) - 3} outro(s) na fila")

        return TraySnapshot(
            state="downloading",
            progress=round(avg_progress, 1),
            progress_bucket=progress_to_bucket(avg_progress),
            speed_mb_s=round(total_speed, 2),
            active_count=len(active),
            paused_vpn_count=len(paused_vpn),
            tooltip=tooltip,
            menu_status_line=menu_status,
            active_lines=active_lines,
        )

    if paused_vpn:
        lead_label = format_job_label(paused_vpn[0])
        suffix = f" (+{len(paused_vpn) - 1})" if len(paused_vpn) > 1 else ""
        tooltip = _truncate(f"{app_name} · Pausado (sem VPN)\n{lead_label}{suffix}", MAX_TOOLTIP_LEN)
        menu_status = f"⚠ Pausado: VPN desconectada ({len(paused_vpn)} {'item' if len(paused_vpn) == 1 else 'itens'})"
        active_lines = [f"• {_truncate(format_job_label(j), 40)} — Aguardando VPN" for j in paused_vpn[:3]]
        return TraySnapshot(
            state="paused_vpn",
            progress=round(paused_vpn[0].progress or 0.0, 1),
            progress_bucket=progress_to_bucket(paused_vpn[0].progress or 0.0),
            speed_mb_s=0.0,
            active_count=len(paused_vpn),
            paused_vpn_count=len(paused_vpn),
            tooltip=tooltip,
            menu_status_line=menu_status,
            active_lines=active_lines,
        )

    if paused_manual:
        lead_label = format_job_label(paused_manual[0])
        suffix = f" (+{len(paused_manual) - 1})" if len(paused_manual) > 1 else ""
        tooltip = _truncate(f"{app_name} · Pausado\n{lead_label}{suffix}", MAX_TOOLTIP_LEN)
        menu_status = f"⏸ Pausado ({len(paused_manual)} {'item' if len(paused_manual) == 1 else 'itens'})"
        active_lines = [f"• {_truncate(format_job_label(j), 40)} — {float(j.progress or 0.0):.0f}% (pausado)" for j in paused_manual[:3]]
        return TraySnapshot(
            state="idle",
            progress=round(paused_manual[0].progress or 0.0, 1),
            progress_bucket=progress_to_bucket(paused_manual[0].progress or 0.0),
            speed_mb_s=0.0,
            active_count=len(paused_manual),
            paused_vpn_count=0,
            tooltip=tooltip,
            menu_status_line=menu_status,
            active_lines=active_lines,
        )

    if recent_error_title:
        short_err = _truncate(recent_error_title, 48)
        tooltip = _truncate(f"{app_name} · Problema no último download\n{short_err}", MAX_TOOLTIP_LEN)
        return TraySnapshot(
            state="error",
            progress=0.0,
            progress_bucket=0,
            speed_mb_s=0.0,
            active_count=0,
            paused_vpn_count=0,
            tooltip=tooltip,
            menu_status_line=f"✖ Erro recente: {short_err}",
            active_lines=[],
        )

    return TraySnapshot(
        state="idle",
        progress=0.0,
        progress_bucket=0,
        speed_mb_s=0.0,
        active_count=0,
        paused_vpn_count=0,
        tooltip=_truncate(f"{app_name} v{app_version} — Pronto (sem downloads)", MAX_TOOLTIP_LEN),
        menu_status_line="✓ Nenhum download em andamento",
        active_lines=[],
    )


class DownloadNotificationTracker:
    """Tracks job state transitions and emits Windows notification events once per transition."""

    def __init__(self) -> None:
        self._known_status: dict[str, str] = {}
        self._seeded: bool = False
        self.recent_error_title: Optional[str] = None

    def clear_recent_error(self) -> None:
        self.recent_error_title = None

    def seed(self, jobs: Iterable[DownloadJob]) -> None:
        self._known_status = {j.id: j.status for j in jobs}
        self._seeded = True

    def update(self, jobs: Iterable[DownloadJob]) -> list[TrayNotificationEvent]:
        job_list = list(jobs)
        if not self._seeded:
            self.seed(job_list)
            return []

        events: list[TrayNotificationEvent] = []
        has_working = any(j.status in WORKING_DOWNLOAD_STATUSES for j in job_list)
        if has_working:
            self.recent_error_title = None

        for job in job_list:
            prev = self._known_status.get(job.id)
            curr = job.status
            self._known_status[job.id] = curr

            if prev == curr:
                continue

            label = format_job_label(job)

            if curr == "completed":
                events.append(
                    TrayNotificationEvent(
                        job_id=job.id,
                        kind="completed",
                        title=_truncate("Download concluído — Plex Curator", MAX_NOTIFY_TITLE_LEN),
                        message=_truncate(
                            f"{label} terminou de baixar e já está organizado no Plex!",
                            MAX_NOTIFY_MSG_LEN,
                        ),
                    )
                )
            elif curr == "failed":
                reason = (job.error_message or "Falha inesperada durante o download.").strip()
                self.recent_error_title = label
                events.append(
                    TrayNotificationEvent(
                        job_id=job.id,
                        kind="error",
                        title=_truncate("Erro no download — Plex Curator", MAX_NOTIFY_TITLE_LEN),
                        message=_truncate(f"{label}: {reason}", MAX_NOTIFY_MSG_LEN),
                    )
                )
            elif curr == "paused_vpn":
                events.append(
                    TrayNotificationEvent(
                        job_id=job.id,
                        kind="warning",
                        title=_truncate("Download pausado (sem VPN)", MAX_NOTIFY_TITLE_LEN),
                        message=_truncate(
                            f"{label} foi pausado por segurança. Conecte a VPN para retomar automaticamente.",
                            MAX_NOTIFY_MSG_LEN,
                        ),
                    )
                )
            elif curr == "cancelled" and prev in ACTIVE_DOWNLOAD_STATUSES:
                err = (job.error_message or "").strip()
                if err and "cancelado pelo usuário" not in err.lower():
                    self.recent_error_title = label
                    events.append(
                        TrayNotificationEvent(
                            job_id=job.id,
                            kind="error",
                            title=_truncate("Problema no download — Plex Curator", MAX_NOTIFY_TITLE_LEN),
                            message=_truncate(f"{label}: {err}", MAX_NOTIFY_MSG_LEN),
                        )
                    )

        return events


def create_tray_icon_image(
    state: str = "idle",
    progress: float = 0.0,
    size: int = 64,
) -> Image.Image:
    """
    Generate a high-contrast Windows system-tray icon that stays legible at 16x16:
    - idle: Amber rounded square + dark play triangle
    - downloading: Dark slate rounded badge + vibrant green circular progress ring + bright downward arrow
    - paused_vpn: Amber-orange rounded badge + pause bars + red corner alert dot
    - error: Amber rounded badge + play triangle + red corner alert dot
    """
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 16)
    radius = size // 4

    if state == "downloading":
        # Dark high-contrast circular/rounded background so the green ring pops next to the clock
        draw.rounded_rectangle(
            [pad, pad, size - pad, size - pad],
            radius=radius,
            fill=(15, 23, 42, 255),
        )
        ring_pad = max(5, size // 10)
        ring_width = max(5, size // 9)
        bbox = [ring_pad, ring_pad, size - ring_pad, size - ring_pad]
        # Background track
        draw.ellipse(bbox, outline=(51, 65, 85, 255), width=ring_width)
        # Foreground progress arc (start at 12 o'clock = -90 deg, sweep clockwise)
        pct = max(0.0, min(100.0, float(progress or 0.0)))
        sweep = max(24.0, (pct / 100.0) * 360.0)  # Minimum visible arc so 0% still clearly looks active
        ring_color = (245, 158, 11, 255) if pct >= 99.5 else (34, 197, 94, 255)
        if sweep >= 359.0:
            draw.ellipse(bbox, outline=ring_color, width=ring_width)
        else:
            draw.arc(bbox, start=-90.0, end=-90.0 + sweep, fill=ring_color, width=ring_width)

        # Bold crisp downward arrow inside the ring
        cx = size // 2
        shaft_w = max(4, size // 8)
        shaft_top = int(size * 0.27)
        shaft_bot = int(size * 0.54)
        draw.rectangle(
            [cx - shaft_w // 2, shaft_top, cx + shaft_w // 2, shaft_bot],
            fill=(248, 250, 252, 255),
        )
        head = [
            (int(size * 0.31), int(size * 0.49)),
            (int(size * 0.69), int(size * 0.49)),
            (cx, int(size * 0.72)),
        ]
        draw.polygon(head, fill=(74, 222, 128, 255))
        return img

    if state == "paused_vpn":
        draw.rounded_rectangle(
            [pad, pad, size - pad, size - pad],
            radius=radius,
            fill=(217, 119, 6, 255),
        )
        # Two crisp pause bars
        bar_w = max(6, size // 7)
        gap = max(5, size // 10)
        top = int(size * 0.28)
        bot = int(size * 0.72)
        cx = size // 2
        draw.rounded_rectangle([cx - gap // 2 - bar_w, top, cx - gap // 2, bot], radius=2, fill=(17, 20, 28, 255))
        draw.rounded_rectangle([cx + gap // 2, top, cx + gap // 2 + bar_w, bot], radius=2, fill=(17, 20, 28, 255))
        # Red alert dot in top-right corner
        dot_r = max(8, size // 5)
        draw.ellipse(
            [size - dot_r * 2 - 1, 1, size - 1, dot_r * 2 + 1],
            fill=(239, 68, 68, 255),
            outline=(17, 20, 28, 255),
            width=max(2, size // 24),
        )
        return img

    # Default idle (or idle with recent error badge)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(229, 160, 13, 255),
    )
    tri = [
        (int(size * 0.38), int(size * 0.27)),
        (int(size * 0.38), int(size * 0.73)),
        (int(size * 0.74), int(size * 0.50)),
    ]
    draw.polygon(tri, fill=(17, 20, 28, 255))

    if state == "error":
        dot_r = max(8, size // 5)
        draw.ellipse(
            [size - dot_r * 2 - 1, 1, size - 1, dot_r * 2 + 1],
            fill=(239, 68, 68, 255),
            outline=(17, 20, 28, 255),
            width=max(2, size // 24),
        )
    return img
