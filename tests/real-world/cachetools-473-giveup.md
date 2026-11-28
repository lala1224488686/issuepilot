# Could not fix issue 473 — copy.copy() of a cache shares internal state with the original

## Blocker

no patch could be applied within the guardrails (1 guardrail denials)

## What was tried

- Located candidates: src/cachetools/__init__.py
- Plan: ## Fix Plan

### Root Cause

`Cache` and its subclasses rely on `__reduce__` / `__getstate__` / `__setstate__` for pickling and deep copy, which reconstruct the object cleanly. Shallow copy (`copy.copy`) bypasses those and falls back to `object.__copy__`, which copies the instance's `__dict__` by reference. Because the internal storage (`__data` dict in `Cache`, plus the `OrderedDict` in `LRUCache` and `TTLCache`, the heap in `TTLCache`, etc.) are mutable objects stored as instance attributes, the original and the copy point to the same structures. `currsize` is an integer so it copies by value, immediately going out of sync when either object mutates.

### Files to Change

**`src/cachetools/__init__.py`** only.

Add a `__copy__` method to the `Cache` base class. The correct implementation creates a new instance of the same type with the same `maxsize`, then populates it. Looking at the existing `__getstate__` / `__setstate__` methods (used by pickle and `deepcopy`) is the right model: `__copy__` should do the same reconstruction but keep references to the original keys and values rather than deep-copying them.

Concretely:
1. Instantiate a new object of the same type with `maxsize` preserved (`cls.__new__` + replaying `__init__` args, or calling `__class__(maxsize=self.maxsize)`).
2. Call `update()` (or the equivalent internal bulk-insert) on the new instance with the current items so that all bookkeeping structures (`currsize`, ordering, heap, etc.) are built correctly through the normal code paths.

Each subclass that maintains extra mutable state beyond what inserting items via the public API reconstructs (e.g. access order in `LRUCache`, expiry heap in `TTLCache`) should be verified to come out correct. If the base-class `__copy__` using `update()` is insufficient for a subclass, that subclass needs its own `__copy__`.

### Verification Method

1. **Unit test** (mirrors the issue's example):
   - Create each cache type (`Cache`, `LRUCache`, `LFUCache`, `TTLCache`, `TLRUCache`), populate it, call `copy.copy()`.
   - Assert the copy has the same items, `maxsize`, and `currsize` as the original.
   - Insert a new item into the copy; assert the original is unchanged (item count, `currsize`, eviction order).
   - Insert a new item into the original; assert the copy is unchanged.
   - For `LRUCache`: access an item in the copy, insert until eviction, verify the evicted key matches the expected LRU order of the copy, not the original.

2. **Regression check**: existing pickle and `deepcopy` tests still pass (the new method must not interfere with `__reduce__`).

3. **Boundary**: copy a full cache (at `maxsize`), insert one item into the copy, confirm exactly one eviction happens in the copy and none in the original.
- Guardrail denials this run: 1
- Changed files before giving up: none

## Suggestion

A human should review the plan and the trace, then either narrow the issue or adjust the guardrail configuration deliberately.
