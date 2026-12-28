#!/bin/sh
# fp32 vs tf32 vs bf16 for ubm_ft on one subject, back to back on the same GPU (fp32 twice = run-to-run jitter)
export MNE_DATA=/models-cc/eeg/mne_data MNE_DATASETS_BNCI_PATH=/models-cc/eeg/mne_data MNE_DATASETS_EEGBCI_PATH=/models-cc/eeg/mne_data
export MOABB_DOWNLOAD_PROVIDER=upstream JOBLIB_MULTIPROCESSING=0 HF_HUB_OFFLINE=1 MI_DEVICE=cuda OMP_NUM_THREADS=4 MPLCONFIGDIR=/tmp/mpl
export CUDA_VISIBLE_DEVICES=${GPU:-1}
PY='import sys; sys.path[:0]=["/work/eeg/.venv/lib/python3.14/site-packages","/work/eeg/mi_eval"]; sys.argv=["run.py"]+sys.argv[1:]; exec(compile(open("/work/eeg/mi_eval/run.py").read(),"/work/eeg/mi_eval/run.py","exec"),{"__file__":"/work/eeg/mi_eval/run.py","__name__":"__main__"})'
cd /tmp
for p in fp32 tf32 bf16 fp32b; do
  t0=$(date +%s.%N)
  MI_PRECISION=${p%b} MI_RESULTS=/work/eeg/results/precision-$p.jsonl /usr/bin/python3.14 -I -c "$PY" \
    --dataset BNCI2014_001 --pipeline ubm_ft --channels all --rest-class --subjects 1 >/dev/null 2>&1
  echo "$p wall $(echo "$(date +%s.%N) - $t0" | bc) s"
done
echo "precision done"
