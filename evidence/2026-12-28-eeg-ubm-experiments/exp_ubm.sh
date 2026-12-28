#!/bin/sh
# UBM fine-tune experiments on BNCI2014_001 subjects 1-3 (same test protocol as phase 1: session 1 -> session 2,
# left/right + rest class, threshold 0.8). Results: results/ubm_exp.jsonl.   sh exp_ubm.sh GPU "TAG;ENV;ARGS" ...
export MNE_DATA=/models-cc/eeg/mne_data MNE_DATASETS_BNCI_PATH=/models-cc/eeg/mne_data MNE_DATASETS_EEGBCI_PATH=/models-cc/eeg/mne_data
export MOABB_DOWNLOAD_PROVIDER=upstream JOBLIB_MULTIPROCESSING=0 HF_HUB_OFFLINE=1 MI_DEVICE=cuda MI_PRECISION=tf32
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 MPLCONFIGDIR=/tmp/mpl MI_RESULTS=/work/eeg/results/ubm_exp.jsonl
export CUDA_VISIBLE_DEVICES=$1; shift
PY='import sys; sys.path[:0]=["/work/eeg/.venv/lib/python3.14/site-packages","/work/eeg/mi_eval"]; sys.argv=["run.py"]+sys.argv[1:]; exec(compile(open("/work/eeg/mi_eval/run.py").read(),"/work/eeg/mi_eval/run.py","exec"),{"__file__":"/work/eeg/mi_eval/run.py","__name__":"__main__"})'
cd /tmp
for spec in "$@"; do
  tag=${spec%%;*}; rest=${spec#*;}; envs=${rest%%;*}; args=${rest#*;}
  echo "== $tag ($envs) $args $(date +%T)"
  env MI_TAG="|$tag" $envs /usr/bin/python3.14 -I -c "$PY" --dataset ${DS:-BNCI2014_001} --channels all --rest-class \
      --subjects ${SUBJ:-1 2 3} $args 2>&1 | grep -E '^\{|xsubj|Error|error' | cut -c1-400
done
echo "exp done $(date +%T)"
