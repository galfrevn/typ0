import os
import sys
import time

ROOT = os.getcwd()
sys.path.insert(0, ROOT)
import pairs


def reference(nums, target):
    seen = {}
    total = 0
    for value in nums:
        total += seen.get(target - value, 0)
        seen[value] = seen.get(value, 0) + 1
    return total


for nums, target in [
    ([], 0),
    ([1, 2, 3, 4], 5),
    ([1, 1, 1], 2),
    ([-3, 3, 0, 0], 0),
    ([5], 10),
    ([0, 0, 0, 0], 0),
    ([-2, -1, 0, 1, 2], 0),
]:
    got = pairs.count_pairs(nums, target)
    expected = reference(nums, target)
    if got != expected:
        sys.exit(f"count_pairs({nums!r}, {target}) = {got}, want {expected}")

nums = [(i * 37) % 1000 for i in range(12000)]
target = 999
expected = reference(nums, target)
start = time.perf_counter()
got = pairs.count_pairs(nums, target)
elapsed = time.perf_counter() - start
if got != expected:
    sys.exit(f"large input returned {got}, want {expected}")
if elapsed > 0.5:
    sys.exit(f"large input took {elapsed:.3f}s, limit is 0.5s")
print("ok")
