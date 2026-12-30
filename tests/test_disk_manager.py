from pathlib import Path
from backend.config import DiskSettings
from backend.database import Database
from backend.disk_manager import DiskManager, classify_disk_safety, extract_drive_root
from backend.models import DiskInfo


def test_extract_drive_root_windows_and_posix():
    assert extract_drive_root(r"H:\Filmes") == "H:\\"
    assert extract_drive_root(r"e:\Filmes_SSD") == "E:\\"
    assert extract_drive_root("p:/Media") == "P:\\"
    assert extract_drive_root(r"\\NAS01\Media") == r"\\NAS01\Media"
    assert extract_drive_root("/Volumes/MediaSSD/Movies") == "/Volumes/MediaSSD"


def test_blocks_google_drive_lucidlink_and_network():
    cfg = DiskSettings()

    # Google Drive virtual mount
    ok_g, reason_g = classify_disk_safety(
        library_path=r"G:\Meu Drive\Series",
        drive_root="G:\\",
        drive_type="fixed",
        volume_label="Google Drive",
        filesystem="FAT32",
        physical_info=None,
        cfg=cfg,
    )
    assert ok_g is False
    assert reason_g is not None

    # LucidLink virtual mount
    ok_l, reason_l = classify_disk_safety(
        library_path=r"L:\Media\TV",
        drive_root="L:\\",
        drive_type="fixed",
        volume_label="LucidLink",
        filesystem="NTFS",
        physical_info=None,
        cfg=cfg,
    )
    assert ok_l is False
    assert "Lucid" in (reason_l or "") or "nuvem" in (reason_l or "").lower()

    # UNC network share
    ok_unc, _ = classify_disk_safety(
        library_path=r"\\NAS01\Media\TV",
        drive_root=r"\\NAS01\Media\TV",
        drive_type="remote",
        volume_label="",
        filesystem="",
        physical_info=None,
        cfg=cfg,
    )
    assert ok_unc is False

    # Real local NVMe NTFS drive
    ok_local, reason_local = classify_disk_safety(
        library_path=r"D:\Plex\Series",
        drive_root="D:\\",
        drive_type="fixed",
        volume_label="MediaNVMe",
        filesystem="NTFS",
        physical_info={"media_type": "NVMe", "bus_type": "NVMe", "friendly_name": "Samsung 990 PRO", "is_virtual": False},
        cfg=cfg,
    )
    assert ok_local is True
    assert reason_local is None


def test_select_best_disk_balances_free_space_and_speed(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    dm = DiskManager(db)
    cfg = DiskSettings(min_free_gb_after_download=25.0, free_space_weight=0.55, speed_weight=0.45)

    fast_nvme = DiskInfo(
        library_section_id="1",
        library_title="Séries",
        library_path=str(tmp_path / "nvme"),
        drive_root="D:\\",
        is_local_allowed=True,
        media_type="NVMe",
        total_gb=2000,
        free_gb=900,
        read_mb_s=3200,
        write_mb_s=2400,
    )
    slow_hdd = DiskInfo(
        library_section_id="1",
        library_title="Séries",
        library_path=str(tmp_path / "hdd"),
        drive_root="E:\\",
        is_local_allowed=True,
        media_type="HDD",
        total_gb=4000,
        free_gb=950,
        read_mb_s=150,
        write_mb_s=130,
    )
    blocked_cloud = DiskInfo(
        library_section_id="1",
        library_title="Séries",
        library_path=r"G:\Meu Drive\Series",
        drive_root="G:\\",
        is_local_allowed=False,
        block_reason="Google Drive bloqueado",
        media_type="Virtual",
        total_gb=10000,
        free_gb=8000,
    )

    sel = dm.select_best_disk(
        disks=[blocked_cloud, slow_hdd, fast_nvme],
        library_section_id="1",
        show_title="Severance",
        show_year=2022,
        season=2,
        required_gb=6.0,
        cfg=cfg,
    )
    assert sel.selected is not None
    # Never chooses blocked cloud drive even with 8 TB free; chooses fast NVMe over similarly sized HDD
    assert sel.selected.drive_root == "D:\\"
