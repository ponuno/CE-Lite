#!/bin/sh
# Host test of the vc9 STL subset: the logic (map red-black invariants, vector, string) on x86-64.
# Layout is checked by the static_asserts in the units' build (sizeof vector = 24, string = 28, iterator = 8).
cd "$(dirname "$0")" && g++ -std=gnu++14 -w -nostdinc++ -I shim -I ../include/vc9 vc9_stl_test.cpp vc9_stl_rt.cpp -o /tmp/vc9_stl_test && /tmp/vc9_stl_test
