"""`qe_ir/core/config.py` 單元測試：缺欄位、型別錯誤、覆寫合併、路徑解析、正式 config.toml 可載入。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core.config import CONFIG_PATH, PROJECT_ROOT, ConfigError, load_config

SCHEMA = {
    ("data", "raw_dir"): (str,),
    ("rank", "k1"): (int, float),
    ("rank", "field_weights"): (dict,),
    ("output", "depth"): (int,),
    ("analyze", "stemming"): (bool,),
}

BASE = """
[data]
raw_dir = "dataset/raw"

[analyze]
stemming = true

[rank]
k1 = 1.2

[rank.field_weights]
name = 3
class = 2

[output]
depth = 1000

[[experiments]]
run_name = "a"

[[experiments]]
run_name = "b"
"""


class ConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.main = self.dir / "config.toml"
        self.local = self.dir / "config.local.toml"
        self.main.write_text(BASE, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def load(self):
        return load_config(self.main, self.local, schema=SCHEMA)

    def test_loads_without_local(self) -> None:
        cfg = self.load()
        self.assertEqual(cfg.get("rank", "k1"), 1.2)
        self.assertEqual(cfg.get("rank", "field_weights"), {"name": 3, "class": 2})

    def test_local_merges_key_by_key(self) -> None:
        self.local.write_text(
            '[rank]\nk1 = 0.9\n[rank.field_weights]\nname = 5\n[llm]\napi_key_env = "X"\n',
            encoding="utf-8",
        )
        cfg = self.load()
        self.assertEqual(cfg.get("rank", "k1"), 0.9)
        # 巢狀表格遞迴合併：name 被覆寫、class 保留
        self.assertEqual(cfg.get("rank", "field_weights"), {"name": 5, "class": 2})
        # 未覆寫的區段保留；新區段加入
        self.assertEqual(cfg.get("data", "raw_dir"), "dataset/raw")
        self.assertEqual(cfg.get("llm", "api_key_env"), "X")

    def test_local_replaces_arrays(self) -> None:
        self.local.write_text('[[experiments]]\nrun_name = "only"\n', encoding="utf-8")
        cfg = self.load()
        self.assertEqual(cfg.data["experiments"], [{"run_name": "only"}])

    def test_missing_key(self) -> None:
        self.main.write_text(BASE.replace("depth = 1000", ""), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"缺少 \[output\]\.depth"):
            self.load()

    def test_missing_section(self) -> None:
        self.main.write_text(BASE.replace('[data]\nraw_dir = "dataset/raw"\n', ""), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"缺少 \[data\] 表格"):
            self.load()

    def test_wrong_type(self) -> None:
        self.main.write_text(BASE.replace("k1 = 1.2", 'k1 = "1.2"'), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"\[rank\]\.k1 必須是 int 或 float"):
            self.load()

    def test_bool_is_not_int(self) -> None:
        self.main.write_text(BASE.replace("depth = 1000", "depth = true"), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"\[output\]\.depth 必須是 int"):
            self.load()

    def test_local_can_introduce_type_error(self) -> None:
        self.local.write_text("[analyze]\nstemming = 1\n", encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"\[analyze\]\.stemming 必須是 bool"):
            self.load()

    def test_invalid_toml(self) -> None:
        self.local.write_text("[rank\n", encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, "無法解析"):
            self.load()

    def test_missing_config_file(self) -> None:
        with self.assertRaisesRegex(ConfigError, "找不到設定檔"):
            load_config(self.dir / "nope.toml", None, schema=SCHEMA)

    def test_path_relative_to_root(self) -> None:
        cfg = self.load()
        self.assertEqual(cfg.path("data", "raw_dir"), self.dir / "dataset" / "raw")

    def test_path_absolute_override(self) -> None:
        abs_dir = self.dir / "elsewhere"
        self.local.write_text(f'[data]\nraw_dir = "{abs_dir.as_posix()}"\n', encoding="utf-8")
        self.assertEqual(self.load().path("data", "raw_dir"), abs_dir)

    def test_get_default_and_missing(self) -> None:
        cfg = self.load()
        self.assertIsNone(cfg.get("demo", "x", None))
        with self.assertRaises(ConfigError):
            cfg.get("demo", "x")

    def test_repo_config_toml_is_valid(self) -> None:
        # 正式 config.toml 必須通過完整 SCHEMA（不讀 config.local.toml，避免受本機設定影響）
        cfg = load_config(CONFIG_PATH, None)
        self.assertEqual(cfg.root, PROJECT_ROOT)
        self.assertEqual(cfg.get("rank", "k1"), 1.2)
        self.assertEqual(cfg.get("rank", "b"), 0.75)
        self.assertEqual(cfg.path("data", "raw_dir"), PROJECT_ROOT / "dataset" / "raw")


class ConfigViewTest(unittest.TestCase):
    """`get_config_view()`：唯讀、不複製；`get_config()` 仍回傳可修改的深複本。"""

    def test_view_is_read_only_and_reused(self) -> None:
        from qe_ir.core import config as cm

        view = cm.get_config_view()
        self.assertIs(view, cm.get_config_view())  # 不複製
        with self.assertRaises(TypeError):
            view["rank"] = {}  # type: ignore[index]
        with self.assertRaises(TypeError):
            view["rank"]["k1"] = 9.0  # type: ignore[index]  巢狀表格也唯讀
        self.assertIsInstance(view.get("experiments", ()), tuple)  # 陣列 → tuple
        self.assertEqual(view["rank"]["k1"], cm.get_config().get("rank", "k1"))

    def test_mutating_get_config_does_not_leak(self) -> None:
        from qe_ir.core import config as cm

        k1 = cm.get_config().get("rank", "k1")
        cfg = cm.get_config()
        cfg.data["rank"]["k1"] = 99.0
        cfg.data["analyze"]["stemming"] = not cfg.data["analyze"].get("stemming", True)
        cfg.data.setdefault("experiments", []).append({"run_name": "x"})
        self.assertEqual(cm.get_config().get("rank", "k1"), k1)
        self.assertEqual(cm.get_config_view()["rank"]["k1"], k1)
        self.assertNotIn({"run_name": "x"}, list(cm.get_config().data.get("experiments", [])))

    def test_frozen_snapshot(self) -> None:
        from qe_ir.core.config import Config

        cfg = Config({"a": {"b": [1, {"c": 2}]}})
        view = cfg.frozen()
        self.assertEqual(view["a"]["b"][1]["c"], 2)
        self.assertIs(view, cfg.frozen())
        with self.assertRaises(TypeError):
            view["a"]["b"][1]["c"] = 3  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
