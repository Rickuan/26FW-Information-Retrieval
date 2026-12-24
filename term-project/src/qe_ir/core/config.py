"""讀取 term-project 設定（CONTRACTS §1；比照 HW3 `rag/config.py`）。

- 讀 `term-project/config.toml`；若 `term-project/config.local.toml` 存在，以它逐鍵覆寫：
  兩邊都是表格（dict）時遞迴合併，其他值（含陣列，例如 `[[experiments]]`）整個取代。
- 載入後依 `SCHEMA` 檢查必要鍵與型別；缺欄位或型別錯誤時 raise `ConfigError`。
- 路徑一律以 `term-project/` 為基準解析（`Config.path`），與目前的工作目錄無關。
"""

from __future__ import annotations

import copy
import os
import tomllib
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # src/qe_ir/core/config.py → term-project/
CONFIG_PATH = PROJECT_ROOT / "config.toml"
LOCAL_CONFIG_PATH = PROJECT_ROOT / "config.local.toml"

# 必要鍵與型別：(區段, 鍵) → 允許的型別。各區段負責人新增鍵時一併登記於此。
# bool 是 int 的子類別，數值型別另外排除 bool（見 _check_type）。
SCHEMA: dict[tuple[str, str], tuple[type, ...]] = {
    ("data", "dataset"): (str,),
    ("data", "raw_dir"): (str,),
    ("data", "license_file"): (str,),
    ("data", "raw_blob_sha1"): (dict,),
    ("data", "processed_dir"): (str,),
    ("data", "features_drop_values"): (list,),
    ("data", "features_attr_only_values"): (list,),
    ("data", "qrels_dedup"): (str,),
    ("analyze", "stemming"): (bool,),
    ("analyze", "stopwords"): (str,),
    ("analyze", "units"): (bool,),
    ("index", "dir"): (str,),
    ("rank", "k1"): (int, float),
    ("rank", "b"): (int, float),
    ("rank", "field_weights"): (dict,),
    ("qe", "expansion_dir"): (str,),
    ("eval", "grade_map"): (dict,),
    ("eval", "binary_threshold"): (int,),
    ("verify", "top10_overlap_min"): (int, float),
    ("verify", "top100_overlap_min"): (int, float),
    ("verify", "kendall_tau_min"): (int, float),
    ("verify", "ndcg10_delta_max"): (int, float),
    ("verify", "dir"): (str,),
    ("verify", "threads"): (int,),
    ("verify", "ndcg10_query_diff"): (int, float),
    ("demo", "engine"): (str,),
    ("demo", "columns"): (list,),
    ("demo", "top_k"): (int,),
    ("demo", "port"): (int,),
    ("demo", "qe_impl"): (str,),
    ("demo", "rocchio_expansion"): (str,),
    ("demo", "llm_expansion"): (str,),
    ("demo", "llm"): (str,),
    ("demo", "llm_mock_responses"): (str,),
    ("demo", "llm_timeout_s"): (int, float),
    ("demo", "llm_demo_cache_dir"): (str,),
    ("demo", "llm_prompt"): (str,),
    ("env", "ram_warn_gb"): (int, float),
    ("env", "disk_warn_gb"): (int, float),
    ("paths", "fixtures_dir"): (str,),
    ("paths", "output_dir"): (str,),
    ("paths", "runs_dir"): (str,),
    ("paths", "experiments_report"): (str,),
    ("paths", "k1_sweep_report"): (str,),
    ("paths", "results_report"): (str,),
    ("paths", "models_report"): (str,),
    ("paths", "ablation_report"): (str,),
    ("paths", "efficiency_report"): (str,),
    ("paths", "ranking_summary_report"): (str,),
    ("rank_report", "model_runs"): (list,),
    ("rank_report", "qe_runs"): (list,),
    ("rank_report", "k1_sweep_model"): (str,),
    ("rank_report", "k1_sweep_reference"): (str,),
    ("rank_report", "k1_sweep"): (list,),
    ("rank_report", "sensitivity_dir"): (str,),
    ("output", "depth"): (int,),
    ("output", "seed"): (int,),
}


class ConfigError(ValueError):
    """設定檔內容不合法（缺欄位、型別錯誤、無法解析）。"""


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """回傳 base 被 override 逐鍵覆寫後的新 dict：兩邊都是 dict 時遞迴，否則整個取代。"""
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _check_type(value: Any, allowed: tuple[type, ...]) -> bool:
    if isinstance(value, bool) and bool not in allowed:
        return False
    return isinstance(value, allowed)


def _validate(cfg: dict[str, Any], schema: dict[tuple[str, str], tuple[type, ...]]) -> None:
    errors: list[str] = []
    for (section, key), allowed in schema.items():
        table = cfg.get(section)
        if not isinstance(table, dict):
            errors.append(f"缺少 [{section}] 表格")
            continue
        if key not in table:
            errors.append(f"缺少 [{section}].{key}")
        elif not _check_type(table[key], allowed):
            names = " 或 ".join(t.__name__ for t in allowed)
            errors.append(f"[{section}].{key} 必須是 {names}，實際為 {table[key]!r}")
    if errors:
        # 同一個區段缺表格只報一次
        raise ConfigError("設定檔不合法：" + "；".join(dict.fromkeys(errors)))


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"無法解析 {path}：{exc}") from exc


class Config:
    """合併後的設定；以 `get`／`path` 取值，路徑以 root（`term-project/`）為基準解析。"""

    def __init__(self, data: dict[str, Any], root: Path = PROJECT_ROOT) -> None:
        self.data = data
        self.root = root
        self._view: Mapping[str, Any] | None = None

    def frozen(self) -> Mapping[str, Any]:
        """`data` 的唯讀快照（表格 → MappingProxyType、陣列 → tuple，遞迴）；第一次呼叫時建立，之後重用。

        只給不會修改 `data` 的 Config 使用（例如 `_cached()`）；之後再改 `data` 不會反映在快照上。
        """
        if self._view is None:
            self._view = _freeze(self.data)
        return self._view

    def get(self, section: str, key: str, default: Any = ...) -> Any:
        """取 `[section].key`；不存在且未給 default 時 raise ConfigError。"""
        table = self.data.get(section)
        if isinstance(table, dict) and key in table:
            return table[key]
        if default is not ...:
            return default
        raise ConfigError(f"缺少 [{section}].{key}")

    def path(self, section: str, key: str) -> Path:
        """`[section].key` 的路徑字串，以 root 為基準轉成絕對路徑（不跟隨 symlink）。"""
        value = self.get(section, key)
        if not isinstance(value, str) or not value:
            raise ConfigError(f"[{section}].{key} 必須是非空的路徑字串，實際為 {value!r}")
        return Path(os.path.normpath(self.root / value))


def load_config(
    config_path: Path | str = CONFIG_PATH,
    local_path: Path | str | None = LOCAL_CONFIG_PATH,
    root: Path | str | None = None,
    schema: dict[tuple[str, str], tuple[type, ...]] = SCHEMA,
) -> Config:
    """讀取並合併設定。

    Args:
        config_path: 主設定檔。
        local_path: 本機覆寫檔；None 或檔案不存在時不覆寫。
        root: 路徑解析的基準；None 時為 config_path 所在目錄。
        schema: 必要鍵與型別（測試可傳入較小的 schema）。
    """
    config_path = Path(config_path)
    if not config_path.is_file():
        raise ConfigError(f"找不到設定檔 {config_path}")
    data = _read_toml(config_path)
    if local_path is not None and Path(local_path).is_file():
        data = _merge(data, _read_toml(Path(local_path)))
    _validate(data, schema)
    return Config(data, Path(root) if root is not None else config_path.parent)


@lru_cache(maxsize=1)
def _cached() -> Config:
    return load_config()


def _freeze(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in obj.items()})
    if isinstance(obj, (list, tuple)):
        return tuple(_freeze(v) for v in obj)
    return obj


def get_config() -> Config:
    """預設設定（config.toml + config.local.toml），整個 process 只讀一次；回傳深複本（呼叫端可自由修改）。"""
    cfg = _cached()
    return Config(copy.deepcopy(cfg.data), cfg.root)


def get_config_view() -> Mapping[str, Any]:
    """預設設定的**唯讀**檢視（不複製；同一個 process 回傳同一個物件）。

    給每次呼叫都要讀設定的熱路徑（例如 `analyze()`）使用，避免 `get_config()` 的深拷貝；
    修改會 raise TypeError，要修改請用 `get_config()` 取得複本。
    """
    return _cached().frozen()
