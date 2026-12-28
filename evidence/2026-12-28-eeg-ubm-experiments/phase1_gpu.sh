#!/bin/sh
# Phase-1 UBM fine-tuning on the GPU workbench (no network there; the venv and data are on /work and /models-cc).
# Resumable: run.py skips finished keys in results/phase1.jsonl. Runs INSIDE the workbench via devctl gpu-bg.
#   sh phase1_gpu.sh GPU DATASET... [windows]   e.g.  sh phase1_gpu.sh 0 BNCI2014_001 BNCI2014_004 windows
#   SUBJ="1 2 3" limits it to those subjects (disjoint lists -> several processes per GPU); OMP env overrides threads
export MNE_DATA=/models-cc/eeg/mne_data MNE_DATASETS_BNCI_PATH=/models-cc/eeg/mne_data MNE_DATASETS_EEGBCI_PATH=/models-cc/eeg/mne_data
export MOABB_DOWNLOAD_PROVIDER=upstream   # data is already local; NEMAR lookups need network (none in the workbench)
export MI_PRECISION=${MI_PRECISION:-tf32}   # tf32 matched fp32 exactly on the precision test, ~20% faster fit
export JOBLIB_MULTIPROCESSING=0   # loky workers would start a bare python without the venv path
export HF_HUB_OFFLINE=1 MI_DEVICE=cuda OMP_NUM_THREADS=${OMP:-8} MKL_NUM_THREADS=${OMP:-8} MPLCONFIGDIR=/tmp/mpl
PY='import sys; sys.path[:0]=["/work/eeg/.venv/lib/python3.14/site-packages","/work/eeg/mi_eval"]; sys.argv=["run.py"]+sys.argv[1:]; exec(compile(open("/work/eeg/mi_eval/run.py").read(),"/work/eeg/mi_eval/run.py","exec"),{"__file__":"/work/eeg/mi_eval/run.py","__name__":"__main__"})'
export CUDA_VISIBLE_DEVICES=$1; shift
WIN=no; DS=""; for a in "$@"; do [ "$a" = windows ] && WIN=yes || DS="$DS $a"; done
cd /tmp
for ds in $DS; do
  for ch in ${CH:-all 8}; do
    for rest in "--rest-class" ""; do
      /usr/bin/python3.14 -I -c "$PY" --dataset $ds --pipeline ubm_ft --channels $ch $rest ${SUBJ:+--subjects $SUBJ} || echo "FAIL $ds $ch $rest"
    done
  done
done
[ $WIN = yes ] && for w in 1.0 2.0 3.0 4.0; do
  /usr/bin/python3.14 -I -c "$PY" --dataset BNCI2014_001 --pipeline ubm_ft --channels all --rest-class --window $w ${SUBJ:+--subjects $SUBJ} || echo "FAIL window $w"
done
echo "phase1 gpu done"
