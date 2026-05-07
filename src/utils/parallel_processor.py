"""
CPU-optimized Parallel Processing for Video Pipeline.
Uses multiprocessing for CPU-bound tasks to bypass GIL.

Use Cases:
- Parallel frame extraction
- Batch OCR processing
- Multi-segment video rendering
- Concurrent API calls
"""

from multiprocessing import Pool, cpu_count
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from typing import Callable, List, Any, Optional
from loguru import logger


class ParallelProcessor:
    """
    Optimized parallel executor for CPU and I/O bound tasks.

    Features:
    - Auto-detects optimal worker count
    - Separate pools for CPU vs I/O tasks
    - Progress tracking
    - Error handling with partial results
    """

    def __init__(
        self,
        max_workers: Optional[int] = None,
        use_processes: bool = True
    ):
        """
        Args:
            max_workers: Number of workers (auto-detected if None)
            use_processes: True for CPU-bound, False for I/O-bound
        """
        if max_workers is None:
            # CPU-bound: Use all cores
            # I/O-bound: Use more workers (2x cores)
            if use_processes:
                max_workers = cpu_count()
            else:
                max_workers = min(cpu_count() * 2, 32)

        self.max_workers = max_workers
        self.use_processes = use_processes

        logger.debug(
            f"ParallelProcessor initialized: "
            f"{max_workers} {'processes' if use_processes else 'threads'}"
        )

    def map(
        self,
        func: Callable,
        items: List[Any],
        chunksize: int = 1,
        show_progress: bool = True
    ) -> List[Any]:
        """
        Execute function in parallel over items.

        Args:
            func: Function to execute (must be picklable for processes)
            items: List of items to process
            chunksize: Items per worker batch
            show_progress: Log progress updates

        Returns:
            List of results (same order as items)
        """
        if not items:
            return []

        if len(items) == 1:
            # No parallelism needed
            return [func(items[0])]

        logger.info(
            f"Processing {len(items)} items with {self.max_workers} workers "
            f"({'processes' if self.use_processes else 'threads'})"
        )

        Executor = ProcessPoolExecutor if self.use_processes else ThreadPoolExecutor

        results = []
        completed = 0

        with Executor(max_workers=self.max_workers) as executor:
            futures = {executor.submit(func, item): i for i, item in enumerate(items)}

            for future in as_completed(futures):
                idx = futures[future]
                try:
                    result = future.result()
                    results.append((idx, result))
                    completed += 1

                    if show_progress and completed % max(len(items) // 10, 1) == 0:
                        logger.debug(f"Progress: {completed}/{len(items)} ({100*completed//len(items)}%)")

                except Exception as e:
                    logger.error(f"Task {idx} failed: {e}")
                    results.append((idx, None))

        # Sort by original order
        results.sort(key=lambda x: x[0])
        return [r for _, r in results]

    def map_unordered(
        self,
        func: Callable,
        items: List[Any],
        chunksize: int = 1
    ) -> List[Any]:
        """
        Execute function in parallel (results may be unordered for speed).

        Use when order doesn't matter (e.g., OCR scanning).
        """
        if not items:
            return []

        Executor = ProcessPoolExecutor if self.use_processes else ThreadPoolExecutor

        with Executor(max_workers=self.max_workers) as executor:
            results = list(executor.map(func, items, chunksize=chunksize))

        return results

    def starmap(
        self,
        func: Callable,
        args_list: List[tuple],
        chunksize: int = 1
    ) -> List[Any]:
        """
        Execute function with multiple arguments per item.

        Example:
            processor.starmap(add, [(1, 2), (3, 4), (5, 6)])
            # Returns [3, 7, 11]
        """
        if not args_list:
            return []

        # Use Pool for starmap (ProcessPoolExecutor doesn't support it)
        if self.use_processes:
            with Pool(processes=self.max_workers) as pool:
                results = pool.starmap(func, args_list, chunksize=chunksize)
        else:
            # ThreadPoolExecutor doesn't have starmap, so we use a wrapper
            def wrapper(args):
                return func(*args)

            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                results = list(executor.map(wrapper, args_list, chunksize=chunksize))

        return results


# Global processor instances (singletons)
_cpu_processor: Optional[ParallelProcessor] = None
_io_processor: Optional[ParallelProcessor] = None


def get_cpu_processor(max_workers: Optional[int] = None) -> ParallelProcessor:
    """Get singleton CPU-bound processor (multiprocessing)."""
    global _cpu_processor
    if _cpu_processor is None:
        _cpu_processor = ParallelProcessor(max_workers=max_workers, use_processes=True)
    return _cpu_processor


def get_io_processor(max_workers: Optional[int] = None) -> ParallelProcessor:
    """Get singleton I/O-bound processor (threading)."""
    global _io_processor
    if _io_processor is None:
        _io_processor = ParallelProcessor(max_workers=max_workers, use_processes=False)
    return _io_processor


# Convenience functions
def parallel_map_cpu(func: Callable, items: List[Any], **kwargs) -> List[Any]:
    """Quick parallel map for CPU-bound tasks."""
    return get_cpu_processor().map(func, items, **kwargs)


def parallel_map_io(func: Callable, items: List[Any], **kwargs) -> List[Any]:
    """Quick parallel map for I/O-bound tasks."""
    return get_io_processor().map(func, items, **kwargs)
