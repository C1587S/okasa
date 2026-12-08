#!/bin/bash
# Synthetic job script. Nothing here ran on a cluster.
#SBATCH --job-name=combine
#SBATCH --partition=demo-cpu
#SBATCH --cpus-per-task=1
#SBATCH --mem=1G
#SBATCH --time=00:10:00
python combine.py
