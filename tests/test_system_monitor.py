from jarvis_pc.system_monitor import SystemMonitor


def test_system_monitor_returns_valid_percentages_and_speeds() -> None:
    snapshot = SystemMonitor().sample()
    assert 0 <= snapshot.cpu_percent <= 100
    assert 0 <= snapshot.ram_percent <= 100
    assert snapshot.ram_used_mb > 0
    assert snapshot.ram_total_mb >= snapshot.ram_used_mb
    assert snapshot.download_mbps >= 0
    assert snapshot.upload_mbps >= 0
    assert snapshot.process_rss_mb > 0
