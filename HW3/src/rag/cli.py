"""查詢 CLI 子指令（`main.py query`，B3，規格 3.4）。"""
from __future__ import annotations

import argparse
import sys
import time

from langchain_core.documents import Document

from rag.config import BuildNotDoneError, ConfigError, get_config, paths, require_build_done
from rag.prompt import build_plain_chain, build_rag_chain, format_docs
from rag.retrieve import retrieve
from rag.vectorstore import EmbedMismatchError

HELP = "查詢並以 LLM 生成回答（支援 none / lexical / semantic / hybrid 與 --compare）"
_COMPARE_SEP = "\n" + "=" * 60 + "\n"


_EXIT_COMMANDS = frozenset({"exit", "quit", ":q"})


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """註冊 `query` 子指令參數。"""
    parser.add_argument("query", nargs="?", default=None, help="要查詢的問題或關鍵字")
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="啟動互動式查詢模式（輸入 exit / quit / :q 或 Ctrl-D 結束）",
    )
    parser.add_argument(
        "--mode",
        choices=("none", "lexical", "semantic", "hybrid"),
        default=None,
        help="檢索模式（預設 hybrid；不可與 --compare 同時使用）",
    )
    parser.add_argument(
        "--k",
        type=int,
        default=None,
        help="送進 LLM 的文件篇數（預設取 config.retrieval.k_final）",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="依序輸出無 RAG（none）與 Hybrid RAG（hybrid）回答以供對照",
    )
    parser.add_argument(
        "--show-context",
        action="store_true",
        help="將送進 LLM 的文件內容印到 stderr",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="停用 process 內 LLM 實例快取",
    )


def _preview(text: str, max_words: int = 30) -> str:
    words = text.split()
    snippet = " ".join(words[:max_words])
    return f"{snippet}..." if len(words) > max_words else snippet


def _print_references(docs: list[Document]) -> None:
    print("\n=== References ===")
    if not docs:
        print("(無符合條件的參考文件)")
        return
    for i, doc in enumerate(docs, 1):
        m = doc.metadata
        sources = "+".join(m.get("sources") or [])
        score = float(m.get("score", 0.0))
        url = m.get("url") or ""
        trec_id = m.get("trec_id") or ""
        print(f"{i}. Document ID#: {trec_id} | {url} | sources: {sources} | score: {score:.6f}")
        print(f'   "{_preview(doc.page_content)}"')


def _run_plain(question: str, *, use_cache: bool) -> None:
    t0 = time.perf_counter()
    answer = build_plain_chain(use_cache=use_cache).invoke({"question": question})
    elapsed = time.perf_counter() - t0
    print("=== Answer (mode: none) ===")
    print(answer)
    print(f"[cli] mode=none llm={elapsed:.2f}s", file=sys.stderr)


def _run_rag(
    question: str,
    *,
    mode: str,
    k: int | None,
    show_context: bool,
    use_cache: bool,
) -> None:
    t0 = time.perf_counter()
    docs = retrieve(question, k=k, mode=mode)  # type: ignore[arg-type]
    t_ret = time.perf_counter() - t0

    if show_context:
        print(f"=== Context (mode: {mode}) ===", file=sys.stderr)
        print(format_docs(docs) or "(無檢索結果)", file=sys.stderr)

    t1 = time.perf_counter()
    answer = build_rag_chain(use_cache=use_cache).invoke({"question": question, "docs": docs})
    t_llm = time.perf_counter() - t1

    print(f"=== Answer (mode: {mode}) ===")
    print(answer)
    _print_references(docs)
    print(f"[cli] mode={mode} retrieve={t_ret:.3f}s llm={t_llm:.2f}s docs={len(docs)}", file=sys.stderr)


def _require_build() -> None:
    """確認索引與向量庫已完成建置。"""
    cfg = get_config()
    p = paths(bool(cfg["runtime"]["use_fixtures"]), cfg)
    require_build_done(p["build_meta"])


def _execute_query(
    question: str,
    *,
    mode: str,
    k: int | None,
    compare: bool,
    show_context: bool,
    use_cache: bool,
) -> None:
    """執行單題查詢（支援 --compare 與單一模式）。"""
    if compare:
        _run_plain(question, use_cache=use_cache)
        print(_COMPARE_SEP)
        _run_rag(
            question,
            mode="hybrid",
            k=k,
            show_context=show_context,
            use_cache=use_cache,
        )
        return
    if mode == "none":
        _run_plain(question, use_cache=use_cache)
    else:
        _run_rag(
            question,
            mode=mode,
            k=k,
            show_context=show_context,
            use_cache=use_cache,
        )


def _run_interactive(
    *,
    mode: str,
    k: int | None,
    compare: bool,
    show_context: bool,
    use_cache: bool,
) -> int:
    """啟動多輪互動查詢 REPL，單輪查詢錯誤不中斷整個 session。"""
    label = "compare" if compare else mode
    print(
        f"[cli] interactive mode={label}（輸入 exit / quit / :q 或 Ctrl-D 結束）",
        file=sys.stderr,
    )
    while True:
        try:
            raw = input("Query> ")
        except (EOFError, KeyboardInterrupt):
            print("\n[cli] 離開互動模式。", file=sys.stderr)
            return 0
        question = raw.strip()
        if not question:
            continue
        if question.lower() in _EXIT_COMMANDS:
            print("[cli] 離開互動模式。", file=sys.stderr)
            return 0
        try:
            _execute_query(
                question,
                mode=mode,
                k=k,
                compare=compare,
                show_context=show_context,
                use_cache=use_cache,
            )
        except (ConfigError, BuildNotDoneError, EmbedMismatchError) as e:
            print(f"前置檢查失敗：{e}", file=sys.stderr)
            return 1
        except ValueError as e:
            print(f"執行錯誤（請確認 Ollama 服務與模型狀態）：{e}", file=sys.stderr)
        except Exception as e:
            print(
                f"查詢失敗：系統或資料狀態異常（{type(e).__name__}），請確認建置產物與設定後重試。",
                file=sys.stderr,
            )


def run(args: argparse.Namespace) -> int:
    """執行 `query` 子指令並回傳 exit code。"""
    if args.compare and args.mode is not None:
        print(
            "參數錯誤：--compare 與 --mode 不可同時使用（--compare 固定對照 none 與 hybrid）。",
            file=sys.stderr,
        )
        return 2
    if args.interactive and args.query is not None:
        print(
            "參數錯誤：--interactive 與位置參數 query 不可同時使用。",
            file=sys.stderr,
        )
        return 2
    if not args.interactive and (args.query is None or not args.query.strip()):
        print("參數錯誤：query 不可為空字串（或改用 --interactive）。", file=sys.stderr)
        return 2
    if args.k is not None and args.k < 1:
        print(f"參數錯誤：--k 必須為 ≥ 1 的整數，實際為 {args.k}。", file=sys.stderr)
        return 2

    mode = args.mode or "hybrid"
    compare = bool(args.compare)
    show_context = bool(args.show_context)
    use_cache = not bool(args.no_cache)
    try:
        if args.interactive:
            if compare or mode != "none":
                _require_build()
            return _run_interactive(
                mode=mode,
                k=args.k,
                compare=compare,
                show_context=show_context,
                use_cache=use_cache,
            )

        if compare:
            _require_build()
        _execute_query(
            args.query,
            mode=mode,
            k=args.k,
            compare=compare,
            show_context=show_context,
            use_cache=use_cache,
        )
        return 0
    except (ConfigError, BuildNotDoneError, EmbedMismatchError) as e:
        print(f"前置檢查失敗：{e}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"執行錯誤（請確認 Ollama 服務與模型狀態）：{e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(
            f"查詢失敗：系統或資料狀態異常（{type(e).__name__}），請確認建置產物與設定後重試。",
            file=sys.stderr,
        )
        return 1
