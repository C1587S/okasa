#!/bin/bash
# Synthetic job script. Nothing here ran on a cluster.
#SBATCH --job-name=month
#SBATCH --partition=demo-cpu
#SBATCH --array=1-12
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G
#SBATCH --time=00:20:00
python month.py "$SLURM_ARRAY_TASK_ID"
