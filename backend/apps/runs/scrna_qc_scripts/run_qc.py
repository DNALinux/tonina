"""Run the QC pipeline of the dnalinux/single-cell-rna-qc image.

Runs inside the container. It adds two things to the packaged
/opt/single-cell-rna-qc/qc_analysis.py, which does the QC itself:

* 10x features/barcodes/matrix files are accepted, not only .h5ad and .h5;
* raw (unfiltered) matrices are refused, because empty droplets would set the
  MAD limits and the real cells would be discarded as outliers.
"""
import argparse
import os
import runpy
import sys
import tempfile
from pathlib import Path

# The container may run as a user without a writable home directory.
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
os.environ.setdefault("NUMBA_CACHE_DIR", "/tmp/numba")

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc
from scipy import sparse
from scipy.io import mmread

PIPELINE = Path("/opt/single-cell-rna-qc/qc_analysis.py")
MIN_MEDIAN_COUNTS = 100


def read_trio(features, barcodes, matrix):
    """Read 10x files whatever their names, plain or gzip-compressed."""
    genes = pd.read_csv(features, sep="\t", header=None, dtype=str, keep_default_na=False)
    cells = pd.read_csv(barcodes, sep="\t", header=None, dtype=str, keep_default_na=False)
    counts = sparse.csr_matrix(mmread(matrix)).T.tocsr().astype(np.float32)
    if counts.shape != (len(cells), len(genes)):
        sys.exit(
            f"Error: the matrix has {counts.shape[1]} genes x {counts.shape[0]} cells, but "
            f"there are {len(genes)} features and {len(cells)} barcodes. "
            "Check that the three files are from the same sample."
        )
    symbols = genes[1] if genes.shape[1] > 1 else genes[0]
    adata = ad.AnnData(
        counts,
        obs=pd.DataFrame(index=cells[0].to_numpy(dtype=object)),
        var=pd.DataFrame(
            {"gene_ids": genes[0].to_numpy(dtype=object)},
            index=symbols.to_numpy(dtype=object),
        ),
    )
    if genes.shape[1] > 2:
        adata = adata[:, (genes[2] == "Gene Expression").to_numpy()].copy()
    adata.var_names_make_unique()
    return adata


def check_counts(adata, mt_pattern):
    if adata.n_obs == 0 or adata.n_vars == 0:
        sys.exit("Error: the input has no cells or no genes.")
    totals = np.asarray(adata.X.sum(axis=1)).ravel()
    median = float(np.median(totals))
    values = adata.X.data if sparse.issparse(adata.X) else np.asarray(adata.X)
    if not np.all(np.mod(values, 1) == 0):
        print(
            "WARNING: the matrix has non-integer values. QC needs raw counts, "
            "not normalized or log-transformed data."
        )
    elif median < MIN_MEDIAN_COUNTS:
        sys.exit(
            f"Error: the median is {median:.0f} counts per barcode, so most barcodes are "
            "probably empty droplets. Use the filtered matrix (filtered_feature_bc_matrix), "
            "not the raw one."
        )
    if not adata.var_names.str.startswith(tuple(mt_pattern.split(","))).any():
        print(
            f"WARNING: no gene name starts with {mt_pattern!r}, so mitochondrial "
            "filtering has no effect. Gene symbols are needed, not Ensembl IDs."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", help=".h5ad file or 10x .h5 file")
    parser.add_argument("--features")
    parser.add_argument("--barcodes")
    parser.add_argument("--matrix")
    parser.add_argument("--sample", required=True, help="Prefix of the .h5ad results")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--mad-counts", type=float, default=5)
    parser.add_argument("--mad-genes", type=float, default=5)
    parser.add_argument("--mad-mt", type=float, default=3)
    parser.add_argument("--mt-threshold", type=float, default=8)
    parser.add_argument("--min-cells", type=int, default=20)
    parser.add_argument("--mt-pattern", default="mt-,MT-", help="Comma-separated prefixes")
    args = parser.parse_args()

    trio = (args.features, args.barcodes, args.matrix)
    if bool(args.input) == any(trio) or (any(trio) and not all(trio)):
        parser.error("give either --input, or all of --features, --barcodes and --matrix")
    if "^" in args.mt_pattern:
        parser.error("--mt-pattern takes plain prefixes such as MT-, not regular expressions")

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    # Next to the results, not in /tmp, which can be small.
    with tempfile.TemporaryDirectory(prefix=".tmp_qc_", dir=output) as tmp:
        if args.input:
            source = Path(args.input).resolve()
            suffix = source.suffix.lower()
            if suffix == ".h5ad":
                adata = ad.read_h5ad(source)
            elif suffix == ".h5":
                adata = sc.read_10x_h5(source)
                adata.var_names_make_unique()
            else:
                sys.exit(f"Error: expected a .h5ad or .h5 file, not {source.name}")
            # The pipeline names its results after its input file.
            staged = Path(tmp) / f"{args.sample}{suffix}"
            staged.symlink_to(source)
        else:
            adata = read_trio(*trio)
            staged = Path(tmp) / f"{args.sample}.h5ad"
            adata.write_h5ad(staged)
        check_counts(adata, args.mt_pattern)
        del adata

        sys.path.insert(0, str(PIPELINE.parent))
        sys.argv = [
            str(PIPELINE),
            str(staged),
            "--output-dir", str(output),
            "--mad-counts", str(args.mad_counts),
            "--mad-genes", str(args.mad_genes),
            "--mad-mt", str(args.mad_mt),
            "--mt-threshold", str(args.mt_threshold),
            "--min-cells", str(args.min_cells),
            "--mt-pattern", args.mt_pattern,
        ]
        runpy.run_path(str(PIPELINE), run_name="__main__")


if __name__ == "__main__":
    main()
