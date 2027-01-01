"""測試用的假社團：真正的社團清單在不進 git 的 config/daily_groups.json，測試不讀它。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from daily import db, publish  # noqa: E402

TEST_GROUPS = {
    f"fbgroup_100000000000000{i}": {"id": f"100000000000000{i}", "name": f"Group {c}", "short": f"Group {c}",
                                "requires_profile": True}  # 舊測試假設每包都發個人頁；不發的由專屬測試關掉
    for i, c in enumerate("ABCD", 1)
}


@pytest.fixture(autouse=True)
def _fake_groups(monkeypatch):
    monkeypatch.setattr(publish, "GROUPS", dict(TEST_GROUPS))
    monkeypatch.setattr(publish, "ALL_PLATFORMS", publish.PLATFORMS + tuple(TEST_GROUPS))
    monkeypatch.setattr(publish, "GROUPS_PER_PACK", 0)  # 舊測試假設每包進全部社團；輪替由專屬測試打開


@pytest.fixture(autouse=True)
def _no_database(monkeypatch, tmp_path):
    """測試一律不碰正式資料庫；要測資料庫的用 test_daily_db.py 的 database fixture（另開測試庫）。"""
    monkeypatch.setattr(db, "CONFIG", tmp_path / "no-mysql.env")
