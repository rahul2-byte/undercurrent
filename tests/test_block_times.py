"""Real block times: the line between them, the rewrite of the raw parts, and node errors."""

import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from undercurrent import config
from undercurrent.live.chain import RpcError
from undercurrent.warehouse import block_times as bt

START = config.WINDOW_BOUNDS["election_2024"][0] + 86_400
BLOCK0 = 62_900_000


def chain_time(block: int) -> int:
    """A made-up chain with 2.2 seconds per block."""
    return START + round((block - BLOCK0) * 2.2)


class FakeNode:
    def __init__(self, fail_first: int = 0):
        self.fail, self.calls = fail_first, 0

    def __call__(self, url, payload, timeout):
        self.calls += 1
        if self.calls <= self.fail:
            raise RpcError("busy")
        return [{"id": q["id"], "result": {"timestamp": hex(chain_time(int(q["params"][0], 16)))}}
                for q in reversed(json.loads(payload))]  # nodes may answer in any order


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    monkeypatch.setattr(bt.time, "sleep", lambda s: None)
    folder = tmp_path / "raw" / "trades"
    folder.mkdir(parents=True)
    blocks = np.sort(np.random.default_rng(1).integers(BLOCK0, BLOCK0 + 20_000, 500))
    pq.write_table(pa.table({  # the source's clock: 2 seconds per block
        "timestamp": pa.array(START + (blocks - BLOCK0) * 2, pa.uint64()),
        "block_number": pa.array(blocks, pa.uint64()),
        "price": np.linspace(0, 1, 500)}), folder / "part-00001.parquet")
    late = config.WINDOW_BOUNDS["recent_2026"][0] + 60
    pq.write_table(pa.table({
        "timestamp": pa.array([late], pa.uint64()), "block_number": pa.array([95_544_800],
                                                                              pa.uint64()),
        "price": [0.5]}), folder / "part-00002.parquet")
    return folder


def test_only_the_wrong_window_is_rewritten_and_the_original_is_kept(raw):
    files = bt.parts()
    assert [p.name for p in files] == ["part-00001.parquet"]
    old = pq.read_table(files[0])
    bt.fetch(BLOCK0, BLOCK0 + 20_000, 250, FakeNode(), log=lambda m: None)
    a = pq.read_table(bt.anchors_path())
    change = bt.rewrite(files, a["block"].to_numpy(), a["ts"].to_numpy())
    new = pq.read_table(files[0])
    want = np.array([chain_time(b) for b in new["block_number"].to_pylist()])
    assert np.abs(new["timestamp"].to_numpy().astype(np.int64) - want).max() <= 1
    assert new.schema == old.schema and new["price"].equals(old["price"])
    assert pq.read_table(bt.originals_dir() / files[0].name).equals(old)
    assert change["trades"] == 500 and 3_900 < change["shift_max_s"] < 4_001
    # A second run starts from the original again, so nothing is shifted twice.
    assert bt.rewrite(files, a["block"].to_numpy(), a["ts"].to_numpy()) == change
    assert pq.read_table(files[0]).equals(new)


def test_a_block_outside_the_known_times_is_an_error():
    with pytest.raises(ValueError, match="outside"):
        bt.real_times(np.array([5, 400]), np.array([0, 250]), np.array([0, 500]))
    with pytest.raises(ValueError, match="increase"):
        bt.real_times(np.array([5]), np.array([0, 250]), np.array([500, 500]))


def test_fetch_continues_and_a_failing_node_is_retried(raw):
    node = FakeNode(fail_first=2)
    bt.fetch(BLOCK0, BLOCK0 + 5_000, 250, node, log=lambda m: None)
    assert node.calls == 3
    bt.fetch(BLOCK0, BLOCK0 + 5_000, 250, node, log=lambda m: None)
    assert node.calls == 3  # everything was there already
    with pytest.raises(RpcError):
        bt.ask([1], FakeNode(fail_first=99))


def test_fix_reports_the_error_before_and_after(raw, monkeypatch):
    late = config.WINDOW_BOUNDS["recent_2026"][0] + 60
    real = chain_time
    monkeypatch.setitem(globals(), "chain_time", lambda b: late if b > 90_000_000 else real(b))
    res = bt.fix(transport=FakeNode(), log=lambda m: None)
    assert res["source_error"]["max_s"] > 3_000 and res["error_after"]["max_s"] <= 1
    assert res["other_windows_error"]["max_s"] == 0
    assert json.loads(config.eval_path("block_times").read_text()) == res
    # the chart: the source falls behind steadily, 0.2 seconds per block
    times, behind = zip(*res["clock"], strict=True)
    assert list(times) == sorted(times) and behind[0] < 60 and 3_900 < behind[-1] <= 4_000


def test_both_sides_of_a_jump_are_drawn(tmp_path):
    block = np.arange(0, 100_000, 10)
    real = START + block * 2
    source = np.where(block < 50_000, real - 7_200, real)  # two hours behind, then right again
    p = tmp_path / "part.parquet"
    pq.write_table(pa.table({"block_number": block, "timestamp": source}), p)
    line = bt.clock([p], np.array([0, 100_000]), np.array([START, START + 200_000]), points=5)
    assert len(line) <= 7 and {s for _, s in line} == {0, 7_200}
    assert any(a[1] == 7_200 and b[1] == 0 and b[0] - a[0] == 20
               for a, b in zip(line, line[1:], strict=False))


def test_an_interrupted_rewrite_leaves_the_part_in_place(raw, monkeypatch):
    """A crash while the corrected file is written: the part is still there and can be redone."""
    part = bt.parts()[0]
    before = part.read_bytes()
    monkeypatch.setattr(bt.pq, "write_table", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        bt.rewrite([part], np.array([0, 10**9]), np.array([0, 2 * 10**9]))
    assert part.read_bytes() == before and bt.parts()[0] == part
    assert (bt.originals_dir() / part.name).read_bytes() == before
