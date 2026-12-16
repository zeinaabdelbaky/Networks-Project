#!/bin/sh
# Runs Experiments 1 and 2 against a server already running on localhost:8080 (Student D).
# Run from the tools/ folder. Results are appended to ../docs/results.csv.
mkdir -p ../docs
CSV=../docs/results.csv
for MODE in ws sse; do
  python loadtest.py --n 20 --mode $MODE --rounds 10 --csv $CSV --label exp1-protocol
done
for N in 2 5 10 25 50 100 200; do
  python loadtest.py --n $N --mode ws --rounds 5 --csv $CSV --label exp2-scalability
done
