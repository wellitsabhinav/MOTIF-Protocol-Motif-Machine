#!/bin/sh
set -eu

benchmark_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cd "$benchmark_dir/../../build/jane_street_benchmark"
sta=${STA:-sta}

if [ "$#" -gt 0 ]; then
    for job in "$@"; do
        "$sta" -no_init -exit "$job" > "${job%.tcl}.log" 2>&1
    done
else
    while IFS= read -r job; do
        "$sta" -no_init -exit "$job" > "${job%.tcl}.log" 2>&1
    done < sta_jobs.txt
fi
