"""`analyze()` 與 `analyzer_ver`：全系統唯一文字處理（CONTRACTS §5）。負責人：A。

規則依 D-10（plans/T02-ranking.md §1）；任何規則改變都必須遞增 `RULES_VERSION`：

1. 彎引號與 prime 轉 ASCII（`’‘′`→`'`、`”“″`→`"`）、`×`→` x `、分數字元（`½`）前後補空白
   → NFKD 去重音（`décor`→`decor`）、`⁄`→`/` → 轉小寫。
2. 英寸：數字後的 `''`、`"`、`' '`、`inch`、`inches`、`in.`、`in`（後面接數字時除外：`3 in 1`）→ `inch`。
3. 英尺：數字後的 `'`（不含 `'s`）、`ft`、`ft.`、`feet`、`foot` → `foot`。
4. 拆開黏在一起的 `NxM`（`18x18`）與「數字 + 固定清單單位」（`7qt`）；型號（`e12`、`w0030`）不拆。
5. token：小數（`72.5`）、分數（`3/4`）為單一 token，其餘取連續字母數字；其他字元一律為分隔。
   單位詞不論前面是否有數字：`feet`、`ft` → `foot`，`inches` → `inch`（Porter 不會把 feet 變成 foot；
   `stemming = false` 時 inches 也要對得到 inch）。規則 2～5 的單位部分由 `[analyze] units` 開關。
6. 去停用詞（nltk english，比對未 stem 的 token）→ Porter（可由 `[analyze] stemming` 關閉）。

**`analyze()` 只接受原始文字，不得對它的輸出再呼叫一次**：Porter 不是冪等的（`farmhouse` → `farmhous`
→ `farmhou`），索引詞（`doc_vector`、`collection_stats` 的詞）直接使用，不再經過 analyze。

所有規則都只在同一行內作用（空白只吃 `[ \\t]`），因此 `analyze(contents)` = 五個欄位的 token 相加。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from functools import lru_cache
from typing import Any

RULES_VERSION = 2  # 改任何規則（含單位清單、停用詞來源）都必須遞增；2：單位詞 feet/ft/inches 正規化

STOPWORD_SOURCES = ("nltk-english", "none")
DEFAULT_SETTINGS: dict[str, Any] = {"stemming": True, "stopwords": "nltk-english", "units": True}
_SETTING_TYPES: dict[str, type] = {"stemming": bool, "stopwords": str, "units": bool}

# 黏在數字後面要拆開的單位（英寸、英尺由 _INCH／_FOOT 處理）。d、m 是 nltk 停用詞，拆開後會被丟掉，
# 因此不拆（`5m` 保持一個 token）
GLUED_UNITS = ("qt", "pcs", "pc", "cm", "mm", "lbs", "lb", "oz", "v", "w", "h", "l", "k", "mah", "gal")

# 單位詞的正規化（token 層級，規則 5）；英寸、英尺的所有寫法最後只剩 inch、foot
UNIT_WORDS = {"feet": "foot", "ft": "foot", "inches": "inch"}

_DOWNLOAD_HINT = "uv run python -m nltk.downloader stopwords"

# ---------- 規則 ----------

_QUOTES = str.maketrans({"’": "'", "‘": "'", "′": "'", "”": '"', "“": '"', "″": '"', "×": " x "})
_NUM = r"(?<![\w.])(\d+(?:\.\d+)?(?:/\d+)?)"  # 一個完整的數字（前面不是字母數字或小數點）
_INCH = re.compile(
    _NUM + r"[ \t]*(?:''|\"|' '|inches\b|inch\b|in\.|in\b(?![ \t]*\d))"
)
_FOOT = re.compile(_NUM + r"[ \t]*(?:'(?!s\b)|ft\b\.?|feet\b|foot\b)")
_GLUED_X = re.compile(r"(?<![^\W\d_])(\d+(?:\.\d+)?)x(?=\d)")
_GLUED_UNIT = re.compile(_NUM + r"(" + "|".join(GLUED_UNITS) + r")\b")
_TOKEN = re.compile(r"\d+(?:\.\d+)+|\d+/\d+|[^\W_]+")


def _vulgar_fraction(ch: str) -> str:
    """`½` → ` 1/2 `（避免 NFKD 後與前面的數字黏成 `51/2`）。"""
    return " " + unicodedata.normalize("NFKD", ch).replace("⁄", "/") + " "


_FRACTIONS = {ord(c): _vulgar_fraction(c) for c in "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"}


def normalize(text: str) -> str:
    """規則 1：引號、分數字元、去重音、小寫。"""
    text = text.translate(_QUOTES).translate(_FRACTIONS)
    text = unicodedata.normalize("NFKD", text).replace("⁄", "/")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def rewrite_units(text: str) -> str:
    """規則 2～4（輸入須已 normalize）。"""
    text = _INCH.sub(r"\1 inch ", text)
    text = _FOOT.sub(r"\1 foot ", text)
    prev = None
    while prev != text:  # 10x15x20：每輪拆一層
        prev, text = text, _GLUED_X.sub(r"\1 x ", text)
    return _GLUED_UNIT.sub(r"\1 \2", text)


# ---------- 停用詞 ----------

def _nltk_stopwords() -> list[str]:
    from nltk.corpus import stopwords

    return stopwords.words("english")


def _nltk_download() -> bool:
    import nltk

    return bool(nltk.download("stopwords", quiet=True))


def load_stopwords(
    loader: Callable[[], Iterable[str]] = _nltk_stopwords,
    download: Callable[[], bool] = _nltk_download,
) -> frozenset[str]:
    """載入 nltk 英文停用詞；資料不存在時下載一次，仍失敗則 raise RuntimeError（不退回空清單）。"""
    try:
        return frozenset(loader())
    except LookupError:
        pass
    try:
        download()
        return frozenset(loader())
    except Exception as exc:  # 離線、下載失敗、下載後仍找不到
        raise RuntimeError(f"找不到 nltk stopwords 資料且無法自動下載；請執行：{_DOWNLOAD_HINT}") from exc


# ---------- Analyzer ----------

def validate_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """`[analyze]` 區段 → 完整設定（缺的鍵用預設值）；未知鍵或型別錯誤 raise ValueError。"""
    unknown = set(settings) - set(DEFAULT_SETTINGS)
    if unknown:
        raise ValueError(f"[analyze] 有未知的鍵：{sorted(unknown)}")
    out = {**DEFAULT_SETTINGS, **settings}
    for key, typ in _SETTING_TYPES.items():
        if not isinstance(out[key], typ):
            raise ValueError(f"[analyze].{key} 必須是 {typ.__name__}：{out[key]!r}")
    if out["stopwords"] not in STOPWORD_SOURCES:
        raise ValueError(f"[analyze].stopwords 必須是 {STOPWORD_SOURCES} 之一：{out['stopwords']!r}")
    return out


@lru_cache(maxsize=1)
def _stemmer():
    from nltk.stem import PorterStemmer

    return PorterStemmer()  # nltk 預設模式（NLTK_EXTENSIONS），同 HW1/HW2


@lru_cache(maxsize=None)
def _porter(token: str) -> str:
    return _stemmer().stem(token)


class Analyzer:
    """依設定建立的 analyzer；`analyze(text)` 回傳 token 清單（保留順序與重複）。"""

    def __init__(self, settings: Mapping[str, Any] | None = None,
                 stopword_loader: Callable[[], frozenset[str]] = load_stopwords) -> None:
        self.settings = validate_settings(settings or {})
        self.stopwords = stopword_loader() if self.settings["stopwords"] == "nltk-english" else frozenset()
        self.version = self._version()

    def _version(self) -> str:
        import nltk

        blob = json.dumps({
            "rules_version": RULES_VERSION,
            "glued_units": GLUED_UNITS,
            "unit_words": UNIT_WORDS,
            "settings": self.settings,
            "stopwords": sorted(self.stopwords),
            "nltk": nltk.__version__ if self.settings["stemming"] or self.stopwords else None,
        }, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return f"a{RULES_VERSION}-" + hashlib.sha1(blob).hexdigest()[:12]

    def analyze(self, text: str) -> list[str]:
        text = normalize(text)
        tokens = _TOKEN.findall(rewrite_units(text) if self.settings["units"] else text)
        if self.settings["units"]:
            tokens = [UNIT_WORDS.get(t, t) for t in tokens]
        tokens = [t for t in tokens if t not in self.stopwords]
        if self.settings["stemming"]:
            tokens = [_porter(t) for t in tokens]
        return tokens

    __call__ = analyze


@lru_cache(maxsize=16)
def _analyzer_for(settings_json: str) -> Analyzer:
    return Analyzer(json.loads(settings_json))


def analyzer_for_settings(section: Mapping[str, Any]) -> Analyzer:
    """依 `[analyze]` 的**實際設定**（補上預設值、驗證後）取得快取的 analyzer。

    實際設定相同（例如 `{}` 與明寫預設值）→ 同一個 analyzer；不同（例如網格覆寫 stemming）→ 不同的
    analyzer 與 `analyzer_ver`。規則版號、單位清單是程式常數，已含在 `analyzer_ver` 中。
    """
    return _analyzer_for(json.dumps(validate_settings(section), sort_keys=True))


_default: tuple[Any, Analyzer] | None = None  # (設定檢視, analyzer)：預設設定的快速路徑


def analyzer_from_config(cfg: Any = None) -> Analyzer:
    """config 的 `[analyze]` 區段對應的 analyzer（快取）。

    cfg 為 None 時讀 `config.get_config_view()`（唯讀、不複製），不呼叫會深拷貝整份設定的 `get_config()`；
    設定檢視物件不變時直接重用上次的 analyzer。
    """
    global _default
    if cfg is not None:
        return analyzer_for_settings(cfg.data.get("analyze", {}))
    from qe_ir.core.config import get_config_view

    view = get_config_view()
    if _default is None or _default[0] is not view:
        _default = (view, analyzer_for_settings(view.get("analyze", {})))
    return _default[1]


def analyze(text: str) -> list[str]:
    """全系統唯一的斷詞（設定取自 config `[analyze]`）。"""
    return analyzer_from_config().analyze(text)


def analyzer_ver() -> str:
    """目前 config 設定下的 analyzer 版本（設定的 hash）。"""
    return analyzer_from_config().version
