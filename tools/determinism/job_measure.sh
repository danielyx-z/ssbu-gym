#!/usr/bin/env bash
# usage: job_measure.sh "<host source files>" <keep|restore> <outdir> <spec>...   (run via job_generic.sh, in the game lock)
# Hot-links the files, runs measure.py once per spec "<mode>:<mask|->:<resets>:<settle>:<launches>"; "restore" puts the
# previous binary back afterwards, "keep" leaves the new one unless a run recorded nothing.
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/determinism
FILES=$1; KEEP=$2; OUT=$3; shift 3; mkdir -p $OUT
W=/home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work
cd /tmp
pkill -x ssbu_native; sleep 2
cp -f $W/ssbu_native $OUT/ssbu_native.prev; mkdir -p $OUT/prevsrc
for f in $FILES; do cp -f $W/$(basename $f) $OUT/prevsrc/; done
restore() { cp -f $OUT/ssbu_native.prev $W/ssbu_native; cp -f $OUT/prevsrc/* $W/; echo restored; }
timeout 600 ssbu-gym-host-link $FILES > $OUT/link.out 2>&1 || { echo "LINK FAILED"; tail -20 $OUT/link.out; restore; exit 1; }
sha256sum $W/ssbu_native
fail=0
for spec in "$@"; do
  IFS=: read mode mask n settle launches <<< "$spec"
  envarg=(); [ "$mask" != "-" ] && envarg=(--env SSBU_RL_DETERMINISTIC_RESET=$mask)
  tag=${mode}_m${mask}_s${settle}
  second=0; [ ${launches:-1} -gt 1 ] && second=4
  timeout 1500 python $T/measure.py --mode $mode --resets $n --resets-second $second --launches ${launches:-1} --settle $settle --frames 240 --no-dump --seed 5 --seed2 9 "${envarg[@]}" --tag $tag --out $OUT > $OUT/$tag.out 2>&1
  echo "$tag rc=$?"; pkill -x ssbu_native; sleep 2
  grep -q "saved [1-9]" $OUT/$tag.log || fail=1
  grep -E "identical|distinct|advanced inside|first differing" $OUT/$tag.out
done
if [ $fail -ne 0 ] || [ $KEEP = restore ]; then restore; fi
sha256sum $W/ssbu_native
