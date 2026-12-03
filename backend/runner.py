"""单进程评测执行器（T-09）。

- `queue.Queue` + 固定 worker 线程池（默认 2，`EVAL_WORKER_THREADS` 1–3）；**不用 Celery/Redis**。
- 任务粒度 = (run, run_target, sample_index)：worker 取任务 → 调 `backend.llm.chat`（超时+重试）→ 写 `run_samples`。
- 状态推进与取消/对账由 SQLite 事务保证：运行不是 `running` 时跳过任务、不写入结果（R-04 / R-13）。
- 线程为 daemon，`shutdown()` 干净退出；测试与生产入口都通过 `create_app` 生命周期关闭。
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

from backend import db, llm, metrics, scoring

logger = logging.getLogger("eval_platform.runner")

DEFAULT_WORKERS = 2
MAX_WORKERS = 3


def resolve_worker_count() -> int:
    """读取 EVAL_WORKER_THREADS（缺省 2，范围 1–3）。"""
    raw = os.environ.get("EVAL_WORKER_THREADS", "")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_WORKERS
    return max(1, min(MAX_WORKERS, value))


class Runner:
    """运行队列与 worker 线程池；一个 db_path 对应一个 Runner。"""

    def __init__(
        self,
        db_path: str | Path,
        *,
        chat_client: Any | None = None,
        judge_client: Any | None = None,
        worker_count: int | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.chat_client = chat_client
        self.judge_client = judge_client
        self.worker_count = worker_count if worker_count is not None else resolve_worker_count()
        self._queue: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._stopped = False
        self._semaphores: dict[int, threading.Semaphore] = {}

    # ---- 生命周期 ----
    def ensure_started(self) -> None:
        with self._lock:
            if self._stopped:
                return
            if any(thread.is_alive() for thread in self._threads):
                return
            self._threads = [
                threading.Thread(target=self._worker_loop, name="eval-worker-%d" % index, daemon=True)
                for index in range(self.worker_count)
            ]
            for thread in self._threads:
                thread.start()

    def shutdown(self, timeout: float = 3.0) -> None:
        """停止 worker：投递哨兵并 join；已阻塞在网络调用的任务最多等待 timeout。"""
        self._stopped = True
        for _ in range(self.worker_count):
            self._queue.put(None)
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=timeout)
        self._threads = [thread for thread in self._threads if thread.is_alive()]

    def active_thread_count(self) -> int:
        return sum(1 for thread in self._threads if thread.is_alive())

    # ---- 入队 ----
    def enqueue_run(self, run_id: int) -> bool:
        """把运行置 running 并把全部 (target, sample) 任务入队。"""
        if self._stopped:
            return False
        run = db.get_run(self.db_path, run_id)
        if run is None:
            return False
        if not db.mark_run_running(self.db_path, run_id):
            return False
        snapshot = json.loads(run["snapshot"])
        sample_count = len(snapshot["dataset"]["samples"])
        targets = db.get_run_targets(self.db_path, run_id)
        with self._lock:
            self._semaphores[run_id] = threading.Semaphore(int(run["concurrency"]))
        self.ensure_started()
        for target in targets:
            for sample_index in range(sample_count):
                self._queue.put((run_id, int(target["id"]), sample_index))
        return True

    # ---- worker ----
    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            try:
                if task is None:
                    return
                self._process_task(task)
            except Exception:  # noqa: BLE001 - 单任务异常不应杀死 worker
                logger.exception("worker task failed")
            finally:
                self._queue.task_done()

    def _process_task(self, task: tuple[int, int, int]) -> None:
        run_id, run_target_id, sample_index = task
        run = db.get_run(self.db_path, run_id)
        if run is None or run["status"] != "running":
            return
        semaphore = self._semaphores.get(run_id)
        if semaphore is not None:
            # 运行级并发上限：同一运行同时执行的样本数不超过 concurrency（默认 2）
            semaphore.acquire()
        try:
            self._run_task(run, run_id, run_target_id, sample_index)
        finally:
            if semaphore is not None:
                semaphore.release()

    def _run_task(
        self, run: Any, run_id: int, run_target_id: int, sample_index: int
    ) -> None:
        context = db.get_task_context(self.db_path, run_id, run_target_id, sample_index)
        if context is None or context["sample_status"] != "pending":
            return
        if not db.mark_sample_running(self.db_path, run_id, context["sample_id"]):
            return

        snapshot = json.loads(run["snapshot"])
        sample = snapshot["dataset"]["samples"][sample_index]
        target = context["target_snapshot"]
        config: dict[str, Any] = {
            "base_url": target.get("base_url", ""),
            "model": target.get("model", ""),
        }
        if target.get("provider") == "openai_compatible":
            config["api_key"] = db.read_settings(self.db_path)["openai_api_key"]
        messages = [
            {"role": "system", "content": target.get("system_prompt", "")},
            {"role": "user", "content": sample["input"]},
        ]

        started = time.monotonic()
        try:
            output = self._chat(
                target.get("provider", "ollama"),
                config,
                messages,
                float(run["timeout_seconds"]),
                int(run["retry_count"]),
            )
        except llm.LLMError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            db.finish_sample(
                self.db_path,
                run_id=run_id,
                sample_id=context["sample_id"],
                success=False,
                output="",
                failure_reason=str(exc)[:500],
                elapsed_ms=elapsed_ms,
            )
            self._finalize_metrics(run_id)
            return
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = int((time.monotonic() - started) * 1000)
            db.finish_sample(
                self.db_path,
                run_id=run_id,
                sample_id=context["sample_id"],
                success=False,
                output="",
                failure_reason=("调用失败：" + str(exc))[:500],
                elapsed_ms=elapsed_ms,
            )
            self._finalize_metrics(run_id)
            return

        generation_ms = int((time.monotonic() - started) * 1000)
        rule_config = snapshot.get("rule_config") or {}
        rubric = snapshot.get("rubric") or {}
        rule: dict | None = None
        try:
            rule = scoring.check_rules(rule_config, output, sample.get("reference", ""))
            judge = scoring.judge_sample(
                lambda judge_messages, timeout: self._judge_chat(
                    target, config, judge_messages, timeout
                ),
                rubric,
                sample,
                output,
                float(run["timeout_seconds"]),
            )
        except scoring.JudgeError as exc:
            db.finish_sample(
                self.db_path,
                run_id=run_id,
                sample_id=context["sample_id"],
                success=False,
                output=output,
                failure_reason=None,
                elapsed_ms=generation_ms,
                judge_error=str(exc)[:500],
                rule_result=rule,
                rule_passed=rule["passed"] if rule is not None else None,
            )
            self._finalize_metrics(run_id)
            return
        except Exception as exc:  # noqa: BLE001
            db.finish_sample(
                self.db_path,
                run_id=run_id,
                sample_id=context["sample_id"],
                success=False,
                output=output,
                failure_reason=("评分失败：" + str(exc))[:500],
                elapsed_ms=generation_ms,
                rule_result=rule,
                rule_passed=rule["passed"] if rule is not None else None,
            )
            self._finalize_metrics(run_id)
            return

        dimensions = {
            dim["key"]: dim for dim in rubric.get("dimensions", []) if dim.get("enabled")
        }
        judge_scores = [
            {
                "key": item["key"],
                "name": dimensions[item["key"]]["name"],
                "weight": dimensions[item["key"]]["weight"],
                "score": item["score"],
                "reason": item["reason"],
            }
            for item in judge["scores"]
        ]
        db.finish_sample(
            self.db_path,
            run_id=run_id,
            sample_id=context["sample_id"],
            success=True,
            output=output,
            failure_reason=None,
            elapsed_ms=generation_ms,
            rule_result=rule,
            rule_passed=rule["passed"],
            weighted_score=judge["weighted_score"],
            judge_tags=judge["tags"],
            judge_scores=judge_scores,
        )
        self._finalize_metrics(run_id)

    def _judge_chat(
        self,
        target: dict[str, Any],
        config: dict[str, Any],
        messages: list[dict],
        timeout_seconds: float,
    ) -> str:
        provider = target.get("provider", "ollama")
        client = self.judge_client
        if client is None or not hasattr(client, "chat"):
            client = self.chat_client
        if client is not None and hasattr(client, "chat"):
            content = client.chat(provider, dict(config), messages, timeout_seconds)
        else:
            content = llm.chat(provider, dict(config), messages, timeout_seconds, retries=0)
        if not isinstance(content, str):
            raise llm.LLMError("裁判返回内容不是字符串")
        return content

    def _finalize_metrics(self, run_id: int) -> None:
        run = db.get_run(self.db_path, run_id)
        if run is not None and run["status"] == "succeeded":
            try:
                metrics.store_run_metrics(self.db_path, run_id)
            except Exception:  # noqa: BLE001 - 指标聚合失败不应杀死 worker
                logger.exception("metrics aggregation failed: run_id=%s", run_id)
            try:
                db.sink_badcases_for_run(self.db_path, run_id)
            except Exception:  # noqa: BLE001 - BadCase 沉淀失败不应杀死 worker
                logger.exception("badcase sinking failed: run_id=%s", run_id)

    def _chat(
        self,
        provider: str,
        config: dict[str, Any],
        messages: list[dict],
        timeout_seconds: float,
        retry_count: int,
    ) -> str:
        if self.chat_client is not None and hasattr(self.chat_client, "chat"):
            content = self.chat_client.chat(provider, dict(config), messages, timeout_seconds)
        else:
            content = llm.chat(
                provider, dict(config), messages, timeout_seconds, retries=retry_count
            )
        if not isinstance(content, str):
            raise llm.LLMError("模型返回内容不是字符串")
        return content
