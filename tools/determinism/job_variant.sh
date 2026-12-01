#!/usr/bin/env bash
# usage: job_variant.sh <srcdir with debug_mode.c> <outdir> <spec>...   (run via job_generic.sh, inside the game lock)
# Hot-links <srcdir>/debug_mode.c into ssbu_native (backup kept), then runs measure.py once per spec
# "<mode>:<mask>:<resets>" (mask = SSBU_RL_DETERMINISTIC_RESET, "-" = unset).  If any run records nothing, the
# previous binary is put back (known-good copy in backups/ssbu_native_before_det_20261201).
source /tmp/ssbu_gym_venv/bin/activate
export SSBU_SAVE_BACKUP=/home/daniel/Projects/SSBU/backups/userdata_save_20261125/save/save_data/system_data.bin
T=/home/daniel/Projects/SSBU/ssbu-gym/tools/determinism
SRC=$1; OUT=$2; shift 2; mkdir -p $OUT
[ -f $SRC/specs ] && set -- $(cat $SRC/specs)      # a spec list beside the source wins over the arguments
W=/home/daniel/Projects/SSBU/ssbu-recomp/build-linux/work
GOOD=/home/daniel/Projects/SSBU/backups/ssbu_native_before_det_20261201
GOODSRC=/home/daniel/Projects/SSBU/backups/work_debug_mode_before_det_20261201.c
pkill -x ssbu_native; sleep 2
cd /tmp
timeout 600 ssbu-gym-host-link $SRC/debug_mode.c > $OUT/link.out 2>&1; L=$?
cat $OUT/link.out | tail -5; echo "link rc=$L"
if [ $L -ne 0 ]; then echo "LINK FAILED: binary left as before"; exit 1; fi
sha256sum $W/ssbu_native
fail=0
for spec in "$@"; do
  IFS=: read mode mask n <<< "$spec"
  envarg=(); [ "$mask" != "-" ] && envarg=(--env SSBU_RL_DETERMINISTIC_RESET=$mask)
  tag=${mode}_m${mask}
  timeout 1000 python $T/measure.py --mode $mode --resets $n --resets-second 0 --launches 1 --no-dump --seed 5 --seed2 9 "${envarg[@]}" --tag $tag --out $OUT > $OUT/$tag.out 2>&1
  rc=$?; echo "$tag rc=$rc"; pkill -x ssbu_native; sleep 2
  grep -q "saved [1-9]" $OUT/$tag.log || fail=1
done
if [ $fail -ne 0 ]; then
  echo "A RUN FAILED: restoring the previous binary"; cp -f $GOOD $W/ssbu_native; cp -f $GOODSRC $W/debug_mode.c; sha256sum $W/ssbu_native
fi
for f in $OUT/*.out; do echo "=== $f"; grep -v "^[0-9:]* L0R" $f | tail -60; done
