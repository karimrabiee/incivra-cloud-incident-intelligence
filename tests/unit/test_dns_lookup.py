import threading
import time
from concurrent.futures import TimeoutError as FutureTimeout

import pytest

from app.monitoring.dns_lookup import LookupManager, ResolverBusyError


def test_same_name_shares_one_thread() -> None:
    release = threading.Event()
    calls: list[str] = []

    def slow(host: str, port: int) -> list[str]:
        calls.append(host)
        release.wait(5)
        return ["93.184.216.34"]

    mgr = LookupManager(pool_size=4, saturation=3)
    futures = [mgr.lookup(slow, "dead.example", 443) for _ in range(20)]
    assert len({id(f) for f in futures}) == 1 and mgr.in_flight == 1
    release.set()
    assert futures[0].result(timeout=2) == ["93.184.216.34"]
    assert calls == ["dead.example"]
    time.sleep(0.05)
    assert mgr.in_flight == 0


def test_saturation_fails_fast_and_protects_capacity() -> None:
    release = threading.Event()

    def hang(host: str, port: int) -> list[str]:
        release.wait(5)
        return ["1.1.1.1"]

    mgr = LookupManager(pool_size=4, saturation=3)
    for i in range(3):
        mgr.lookup(hang, f"hostile{i}.example", 443)
    with pytest.raises(ResolverBusyError):
        mgr.lookup(hang, "innocent.example", 443)
    release.set()


def test_saturated_lookup_uses_recent_known_good_answer_only() -> None:
    release = threading.Event()

    def resolver(host: str, port: int) -> list[str]:
        if host.startswith("hostile"):
            release.wait(5)
        return ["203.0.113.7"]

    mgr = LookupManager(pool_size=4, saturation=3)
    assert mgr.lookup(resolver, "good.example", 443).result(timeout=2) == ["203.0.113.7"]
    for i in range(3):
        mgr.lookup(resolver, f"hostile{i}.example", 443)
    assert mgr.lookup(resolver, "good.example", 443).result(timeout=1) == ["203.0.113.7"]
    with pytest.raises(ResolverBusyError):
        mgr.lookup(resolver, "never-seen.example", 443)
    release.set()


def test_results_are_not_cached_in_normal_operation() -> None:
    answers = iter([["8.8.8.8"], ["10.0.0.1"]])  # a rebinding resolver
    mgr = LookupManager(pool_size=2, saturation=2)
    first = mgr.lookup(lambda h, p: next(answers), "rebind.example", 443).result(timeout=2)
    time.sleep(0.05)
    second = mgr.lookup(lambda h, p: next(answers), "rebind.example", 443)
    # different lambda objects: independent keys, and nothing is served from memory
    assert first == ["8.8.8.8"] and second.result(timeout=2) == ["10.0.0.1"]
    with pytest.raises(FutureTimeout):
        mgr.lookup(lambda h, p: time.sleep(1) or [], "slow.example", 443).result(timeout=0.01)
